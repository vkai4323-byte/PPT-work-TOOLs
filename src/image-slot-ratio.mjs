const standardRatios = ['16:9', '4:3', '3:4', '9:16'];
const ratioLabel = standardRatios.join('、');
const fits = (width, height, ratio) => Math.abs(width / height / ratio - 1) <= 0.005;

export function imageSlotRatioError({width, height, aspectRatio, ratioExceptionReason}) {
  if (![width, height].every(n => Number.isFinite(n) && n > 0)) {
    return '图片图位需要可测量的正宽高。';
  }
  const size = `${width} × ${height}`;
  if (aspectRatio === undefined && ratioExceptionReason === undefined) {
    if (standardRatios.some(ratio => fits(width, height, ratioValue(ratio)))) return null;
    return `图片图位实际宽高为 ${size}，应使用 ${ratioLabel}，或声明所需比例和例外原因。`;
  }
  if (typeof aspectRatio !== 'string' || !/^[1-9]\d{0,5}:[1-9]\d{0,5}$/.test(aspectRatio)) {
    return '图片图位比例须以正整数宽:高填写，例如 16:9。';
  }
  const value = ratioValue(aspectRatio);
  if (!standardRatios.some(ratio => ratioValue(ratio) === value) &&
      !(typeof ratioExceptionReason === 'string' && ratioExceptionReason.trim())) {
    return `图片图位比例 ${aspectRatio} 需要说明例外原因，默认比例为 ${ratioLabel}。`;
  }
  return fits(width, height, value) ? null : `图片图位实际宽高为 ${size}，与声明的 ${aspectRatio} 不符。`;
}

function ratioValue(ratio) {
  const [width, height] = ratio.split(':').map(Number);
  return width / height;
}
