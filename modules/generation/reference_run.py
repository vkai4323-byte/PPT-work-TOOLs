import argparse
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import sys
import uuid

from PIL import Image

from providers import inspect_binding
from reference_inputs import ReferenceTransport, authorize_reference, materialize, validate_reference_plan
from slot_jobs import atomic_json, locked, read_retry


TERMINAL_FAILURES = {
    "failed": "failed", "failure": "failed", "error": "failed",
    "cancelled": "cancelled", "canceled": "cancelled",
    "expired": "expired", "rejected": "rejected",
}
TERMINAL_STATES = frozenset(TERMINAL_FAILURES.values())


def exit_code(record):
    if record.get("state") == "provider_status_unknown":
        return 4
    return 3 if record.get("state") in TERMINAL_STATES else 0


def load(file):
    return json.loads(Path(file).read_text(encoding="utf-8-sig"))


def check(plan, provider_config):
    plan_hash = validate_reference_plan(plan)
    file = Path(provider_config)
    if hashlib.sha256(file.read_bytes()).hexdigest() != plan["provider_config_sha256"]:
        raise ValueError("upload_configuration_changed")
    config = load(file)
    if set(config) != {"upload_path", "document_source", "document_read_date", "upload_billing_status"}:
        raise ValueError("minimal_documented_upload_configuration_required")
    if not config["document_source"] or not config["document_read_date"]:
        raise ValueError("actual_upload_document_review_required")
    return plan_hash, config


def provider(runtime, config):
    binding = load(Path(runtime) / "provider-bindings/monet.json")
    inspect_binding(binding)
    spec = importlib.util.spec_from_file_location("existing_verified_monet_provider", binding["adapter_file"])
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    base = getattr(module, binding["entry_class"])(binding["package_directory"])
    return ReferenceTransport(base, config["upload_path"])


def execute(action, plan, config, plan_hash, approval, directory, transport_factory):
    if plan_hash != validate_reference_plan(plan):
        raise ValueError("reference_hash_conflict")
    directory = Path(directory)
    with locked(directory):
        file = directory / "reference-job.json"
        if action == "upload":
            authorize_reference(plan, approval)
            if file.exists():
                record = load(file)
                if record["request_hash"] != plan_hash:
                    raise ValueError("existing_reference_job_plan_conflict")
                if record["state"] in ("uploads_verified", "accepted", "pending", "result_available", "downloaded_not_reviewed"):
                    return record
                raise ValueError("uncertain_reference_upload_do_not_resend")
            transport = transport_factory()
            record = {
                "job_id": plan["job_id"], "request_hash": plan_hash,
                "authorization_id": approval["authorization_id"],
                "state": "upload_uncertain_do_not_resend", "uploads": [],
                "provider_task_id": None,
            }
            with open(file, "x", encoding="utf-8") as stream:
                json.dump(record, stream)
                stream.flush()
                os.fsync(stream.fileno())
            for reference in plan["references"]:
                association = transport.upload(reference)
                record["uploads"].append(dict(association, source_sha256=reference["sha256"], download_verified=False))
                atomic_json(file, record)
                verified = read_retry(lambda: transport.verify_uploaded_pixels(reference, association))
                record["uploads"][-1] = verified
                atomic_json(file, record)
            record["state"] = "uploads_verified"
            atomic_json(file, record)
            return record
        if not file.exists():
            raise ValueError("reference_upload_record_required")
        record = load(file)
        if record["request_hash"] != plan_hash:
            raise ValueError("reference_plan_changed")
        if action == "verify":
            if record["state"] not in ("upload_uncertain_do_not_resend", "uploads_verified"):
                raise ValueError("do_not_change_existing_paid_task")
            if len(record.get("uploads", [])) != len(plan["references"]):
                raise ValueError("partial_upload_requires_reconciliation")
            for index, reference in enumerate(plan["references"]):
                verified = read_retry(lambda: transport_factory().verify_uploaded_pixels(reference, record["uploads"][index]))
                record["uploads"][index] = verified
            record["state"] = "uploads_verified"
        elif action == "submit":
            authorize_reference(plan, approval)
            if record["authorization_id"] != approval["authorization_id"] or record["state"] != "uploads_verified":
                raise ValueError("existing_or_uncertain_paid_submission_do_not_resend")
            params = materialize(plan, record["uploads"])
            record.update(state="submission_uncertain_do_not_resend", wire_request_hash=hashlib.sha256(
                json.dumps({"params": params}, sort_keys=True, ensure_ascii=False).encode("utf-8")
            ).hexdigest())
            atomic_json(file, record)
            task_id = transport_factory().submit(params)
            if not isinstance(task_id, str) or not re.fullmatch(r"[A-Za-z0-9_:-]{1,128}", task_id):
                raise ValueError("unconfirmed_task_id_do_not_resend")
            record.update(state="accepted", provider_task_id=task_id)
        elif action == "status":
            if record["state"] in TERMINAL_STATES or record["state"] == "downloaded_not_reviewed":
                return record
            task_id = record.get("provider_task_id")
            if not task_id:
                raise ValueError("confirmed_existing_task_required")
            result = read_retry(lambda: transport_factory().status(task_id))
            if result.get("task_id") != task_id:
                raise ValueError("reference_task_identity_conflict")
            images = result.get("output", {}).get("images", [])
            raw_status = result.get("status")
            if not isinstance(raw_status, str):
                raise ValueError("provider_status_string_required")
            normalized_status = raw_status.strip().lower()
            if normalized_status == "success" and (
                len(images) != 1 or not re.fullmatch(r"static/image/[A-Za-z0-9_./-]+", str(images[0]))
                or ".." in images[0].split("/")
            ):
                raise ValueError("unsafe_reference_result_location")
            next_state = "result_available" if normalized_status == "success" else TERMINAL_FAILURES.get(normalized_status)
            if next_state is None:
                next_state = "pending" if normalized_status in ("pending", "running", "queued", "processing", "accepted", "created", "submitted", "waiting") else "provider_status_unknown"
            if record["state"] == "result_available" and next_state != "result_available":
                raise ValueError("provider_success_state_regression")
            record.update(
                state=next_state,
                provider_status=dict(
                    {key: result[key] for key in ("task_id", "provider_child_task_id", "status", "usage") if key in result},
                    output={"images": images} if normalized_status == "success" else {},
                ),
            )
        elif action == "download":
            status = record.get("provider_status", {})
            if status.get("task_id") != record.get("provider_task_id") or str(status.get("status", "")).strip().lower() != "success":
                raise ValueError("confirmed_success_required")
            output = directory / "provider-original.png"
            data = output.read_bytes() if output.exists() else read_retry(
                lambda: transport_factory().download(status["output"]["images"][0])
            )
            if len(data) >= 64 * 1024 * 1024:
                raise ValueError("oversize_provider_image")
            with Image.open(io.BytesIO(data)) as image:
                if image.format != "PNG":
                    raise ValueError("provider_original_not_png")
                size = list(image.size)
                image.verify()
            if not output.exists():
                temporary = directory / ("download-" + uuid.uuid4().hex + ".partial")
                try:
                    with open(temporary, "xb") as stream:
                        stream.write(data)
                        stream.flush()
                        os.fsync(stream.fileno())
                    os.link(temporary, output)
                finally:
                    if temporary.exists():
                        temporary.unlink()
            record.update(
                state="downloaded_not_reviewed", output_file=str(output),
                actual_pixels=size, requested_pixels=[2048, 1152],
                dimensions_match_requested=size == [2048, 1152],
                output_sha256=hashlib.sha256(data).hexdigest(),
                identity_review="pending", baked_title_review="pending", visual_review="pending",
            )
        else:
            raise ValueError("unsupported_reference_action")
        atomic_json(file, record)
        return record


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["check", "upload", "verify", "submit", "status", "download"])
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--provider-config", type=Path, required=True)
    parser.add_argument("--runtime-root", type=Path)
    parser.add_argument("--jobs-root", type=Path)
    parser.add_argument("--approval", type=Path)
    parser.add_argument("--execute-authorized", action="store_true")
    arguments = parser.parse_args()
    plan = load(arguments.plan)
    plan_hash, config = check(plan, arguments.provider_config)
    if arguments.action == "check":
        print(json.dumps({
            "state": "reference_plan_checked_not_payment_approved", "plan_hash": plan_hash,
            "reference_count": len(plan["references"]), "credential_reads": 0,
            "network_requests": 0, "paid_submissions": 0, "reference_generation_verified": False,
        }))
        return 0
    if not arguments.execute_authorized or not arguments.runtime_root or not arguments.jobs_root:
        raise ValueError("explicit_live_reference_action_required")
    approval = load(arguments.approval) if arguments.approval else {}
    if arguments.action in ("upload", "submit"):
        authorize_reference(plan, approval)
    result = execute(
        arguments.action, plan, config, plan_hash, approval,
        arguments.jobs_root / plan["job_id"], lambda: provider(arguments.runtime_root, config),
    )
    allowed = ("state", "job_id", "actual_pixels", "requested_pixels", "dimensions_match_requested", "output_sha256", "visual_review")
    print(json.dumps({key: result[key] for key in allowed if key in result}, ensure_ascii=False))
    return exit_code(result)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as error:
        print(json.dumps({"state": "blocked_or_failed", "error_type": type(error).__name__, "no_automatic_resubmit": True}))
        raise SystemExit(2)
