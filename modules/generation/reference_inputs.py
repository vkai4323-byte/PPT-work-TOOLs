import hashlib
import io
import json
from pathlib import Path
import re
import urllib.request
import uuid

from PIL import Image

from slot_jobs import digest


def image_bytes(file, expected_hash):
    data = Path(file).read_bytes()
    if not data or len(data) >= 50 * 1024 * 1024:
        raise ValueError("reference_image_size_limit")
    if hashlib.sha256(data).hexdigest() != expected_hash:
        raise ValueError("reference_image_changed")
    with Image.open(io.BytesIO(data)) as image:
        if image.format not in ("PNG", "JPEG"):
            raise ValueError("local_reference_format_guard")
        image.verify()
        mime = "image/png" if image.format == "PNG" else "image/jpeg"
    return data, mime


def validate_reference_plan(plan):
    for field in ("job_id", "slot_id", "slide_id"):
        if not isinstance(plan.get(field), str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", plan[field]):
            raise ValueError("invalid_" + field)
    if plan.get("mode") != "reference_single_sample" or plan.get("generation_rules_version") != 4:
        raise ValueError("isolated_reference_trial_required")
    if plan.get("title_render_mode") != "provider_pixels" or not plan.get("title_text"):
        raise ValueError("provider_original_title_required")
    if not plan.get("identity_target") or plan.get("preflight_review") != "passed":
        raise ValueError("identity_and_actual_reference_review_required")
    params = plan.get("provider_params", {})
    if set(params) != {"model", "prompt", "size", "n", "quality", "output_format", "background"}:
        raise ValueError("references_materialized_only_from_verified_uploads")
    if params["model"] != "gpt-image-2" or params["n"] != 1 or params["quality"] != "medium":
        raise ValueError("single_medium_trial_only")
    if params["output_format"] != "png" or params["background"] != "opaque" or params["size"] != "2048x1152":
        raise ValueError("documented_16_9_opaque_trial_required")
    if plan["title_text"] not in params["prompt"]:
        raise ValueError("exact_title_missing_from_prompt")
    references = plan.get("references", [])
    if not isinstance(references, list) or len(references) != 1:
        raise ValueError("only_verified_single_reference_supported")
    if not any(reference.get("role") in ("creator_identity", "character_identity") for reference in references):
        raise ValueError("identity_reference_required")
    seen = set()
    for reference in references:
        if not reference.get("source") or not reference.get("actual_review") or reference.get("review_status") != "passed":
            raise ValueError("reference_provenance_and_review_required")
        image_bytes(reference["file"], reference["sha256"])
        if reference["sha256"] in seen:
            raise ValueError("duplicate_reference_bytes")
        seen.add(reference["sha256"])
    if not re.fullmatch(r"[0-9a-f]{64}", str(plan.get("provider_config_sha256", ""))):
        raise ValueError("documented_upload_config_hash_required")
    return digest(plan)


def authorize_reference(plan, approval):
    plan_hash = validate_reference_plan(plan)
    if approval.get("approved_by_user") is not True or approval.get("authorized_plan_hashes") != [plan_hash]:
        raise ValueError("new_exact_single_plan_payment_authorization_required")
    if approval.get("scope") != "reference_single_sample" or approval.get("billing_pool") != "personal":
        raise ValueError("old_six_image_authorization_not_applicable")
    if not approval.get("authorization_id") or not approval.get("customer_confirmation"):
        raise ValueError("explicit_new_customer_confirmation_required")
    if set(approval.get("authorized_actions", [])) != {"upload_references", "submit_one_image"}:
        raise ValueError("upload_and_generation_scope_required")
    if approval.get("fee_uncertainty_acknowledged") is not True:
        raise ValueError("upload_and_generation_billing_uncertainty_required")
    return plan_hash


def verified_association(response):
    if response.get("code") != 0:
        raise ValueError("upload_business_rejection")
    data = response.get("data", {})
    path = data.get("path")
    if not isinstance(path, str) or not re.fullmatch(r"static/image/[A-Za-z0-9_./-]+", path):
        raise ValueError("upload_not_a_documented_image_association")
    if ".." in path.split("/") or data.get("media_type") not in (None, "image"):
        raise ValueError("unsafe_or_wrong_media_association")
    return {"path": path, "image_id": data.get("image_id"), "object_id": data.get("_id")}


def materialize(plan, uploads):
    validate_reference_plan(plan)
    if len(uploads) != len(plan["references"]):
        raise ValueError("all_reference_uploads_required")
    paths = []
    for reference, upload in zip(plan["references"], uploads):
        if upload.get("source_sha256") != reference["sha256"] or upload.get("download_verified") is not True:
            raise ValueError("verified_reference_pixels_required")
        association = verified_association({"code": 0, "data": {"path": upload["path"], "media_type": "image"}})
        paths.append(association["path"])
    return dict(plan["provider_params"], images=paths)


class ReferenceTransport:
    def __init__(self, base_provider, upload_path):
        if not isinstance(upload_path, str) or not re.fullmatch(r"/[A-Za-z0-9_/-]+", upload_path):
            raise ValueError("documented_upload_path_required")
        if ".." in upload_path.split("/"):
            raise ValueError("unsafe_upload_path")
        self.base = base_provider
        self.upload_path = upload_path

    def upload(self, reference):
        data, mime = image_bytes(reference["file"], reference["sha256"])
        boundary = "workbench-" + uuid.uuid4().hex
        suffix = ".png" if mime == "image/png" else ".jpg"
        chunks = []
        for name, value in (("version", "v2"), ("with_ext", "true")):
            chunks.append(
                f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode()
            )
        chunks.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="reference{suffix}"\r\nContent-Type: {mime}\r\n\r\n'.encode()
        )
        chunks.extend([data, f"\r\n--{boundary}--\r\n".encode()])
        token = self.base.client.signed_token(*self.base.auth())
        request = urllib.request.Request(
            self.base.config["base_url"] + self.upload_path,
            data=b"".join(chunks),
            headers={"Authorization": "Bearer " + token, "Content-Type": "multipart/form-data; boundary=" + boundary},
            method="POST",
        )
        opener = urllib.request.build_opener(self.base.client.SameOriginRedirect())
        with opener.open(request, timeout=60) as response:
            receipt = json.loads(response.read(1024 * 1024).decode("utf-8"))
        return verified_association(receipt)

    def verify_uploaded_pixels(self, reference, association):
        data = self.base.download(association["path"])
        if hashlib.sha256(data).hexdigest() != reference["sha256"]:
            raise ValueError("uploaded_bytes_changed_requires_review")
        image_bytes_from_provider = io.BytesIO(data)
        with Image.open(image_bytes_from_provider) as image:
            image.verify()
        return dict(association, source_sha256=reference["sha256"], download_verified=True)

    def submit(self, params):
        return self.base.submit(params)

    def status(self, task_id):
        return self.base.status(task_id)

    def download(self, path):
        return self.base.download(path)
