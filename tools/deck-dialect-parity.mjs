// Ports the measured margin and single-edge border behavior from SuperADC 0.600.0
// into the 0.580.0 deck renderer. The functions below run inside its browser scope.
export const dialectParityEvidence = {
  sourceVersion: '0.600.0',
  sourceBundleSHA256: '08c2926dc587a10905729e5d1df2588daad39e6ec360bdda0a688a4651282fe0',
  changes: ['Measure supported non-negative px or auto margin on div and text blocks', 'Export a single solid accent border as an editable path']
};

function borderInfo(css, opacity) {
  const sides = ['Top', 'Right', 'Bottom', 'Left'];
  const painted = sides.filter(side => parseFloat(css['border' + side + 'Width']) > 0 && css['border' + side + 'Style'] !== 'none');
  if (!painted.length) return null;
  const [side] = painted;
  const width = css['border' + side + 'Width'];
  const style = css['border' + side + 'Style'];
  const color = css['border' + side + 'Color'];
  if (painted.length === 1 && style === 'solid') return {side, w: parseFloat(width), color: I(color, opacity)};
  const uniform = sides.every(edge => css['border' + edge + 'Width'] === width &&
    css['border' + edge + 'Style'] === style && css['border' + edge + 'Color'] === color);
  return uniform ? {w: parseFloat(width), color: I(color, opacity), dash: style} : {nonUniform: true};
}

function accentBorder(border, box, radius, elementPath) {
  const {side, w: width, color} = border;
  const vertical = side === 'Left' || side === 'Right';
  const length = vertical ? box.h : box.w;
  const depth = vertical ? box.w : box.h;
  const corner = Math.min(radius, length / 2, depth / 2);
  const inner = Math.max(0, corner - width);
  const join = Math.max(corner, width);
  const arc = 0.5522847498307936;
  const bend = corner * (1 - arc);
  const edge = [
    ['M', 0, corner], ['C', 0, bend, bend, 0, corner, 0], ['L', length - corner, 0],
    ['C', length - bend, 0, length, bend, length, corner], ['L', length, join],
    ['C', length, join - inner * arc, length - bend, width, length - corner, width],
    ['L', corner, width], ['C', bend, width, 0, join - inner * arc, 0, join], ['Z']
  ];
  const point = (x, y) => {
    if (side === 'Right') return [box.x + box.w - y, box.y + x];
    if (side === 'Bottom') return [box.x + box.w - x, box.y + box.h - y];
    if (side === 'Left') return [box.x + y, box.y + box.h - x];
    return [box.x + x, box.y + y];
  };
  const cmds = edge.map(([command, ...coords]) => {
    const result = [command];
    for (let i = 0; i < coords.length; i += 2) result.push(...point(coords[i], coords[i + 1]));
    return result;
  });
  return {type: 'path', name: 'border-' + side.toLowerCase(), path: elementPath, box, cmds, fill: color ? {type: 'solid', color} : null, line: null, closed: true};
}

export function applyDeckDialectParity(source) {
  let code = source;
  const replace = (target, next) => {
    if (code.split(target).length !== 2) throw new Error('Deck dialect parity patch target changed: ' + String(target).slice(0, 120));
    code = code.replace(target, () => next);
  };
  replace('oe = c.some(function(pe) {\n        return pe.test(V);\n      });', String.raw`margin = /^margin-(top|right|bottom|left)$/.test(V);
      var oe = margin ? /^(DIV|H1|H2|H3|P|UL|OL)$/.test(P.tagName) && /^(auto|(?:\d+(?:\.\d+)?|\.\d+)px)$/.test(W) : c.some(function(pe) {
        return pe.test(V);
      });`);
  const borderStart = code.indexOf('  function A(P, C) {\n    var N = parseFloat(P.borderTopWidth);');
  const borderEnd = code.indexOf('  function T(P, C) {', borderStart);
  if (borderStart < 0 || borderEnd < 0) throw new Error('Deck border parser patch target changed');
  replace(code.slice(borderStart, borderEnd),
    [borderInfo.toString(), accentBorder.toString()].map(fn => fn.split('\n').map(line => '  ' + line).join('\n')).join('\n') + '\n');
  replace('parseFloat(P.borderTopWidth) && P.borderTopStyle !== "none"',
    '["Top", "Right", "Bottom", "Left"].some(side => parseFloat(P["border" + side + "Width"]) && P["border" + side + "Style"] !== "none")');
  replace(`function ne(P, C, N) {
    var V = getComputedStyle(P), W = L(P), oe = A(V, C);
    oe && oe.nonUniform && m("error", P, "边框四边必须一致（单边强调线请用单独的元素）");
    var de = T(V, C);
    return de && de.spread && m("error", P, "box-shadow 不支持 spread"), { type: "shape", name: P.tagName.toLowerCase(), path: h(P), geom: N, radius: R(V), box: W, fill: B(V, C), line: oe && !oe.nonUniform ? oe : null, effects: de ? [de] : [] };
  }`, `function ne(P, C, N, text) {
    const style = getComputedStyle(P), box = L(P), border = borderInfo(style, C), radius = R(style);
    const supportedAccent = border?.side && /^(DIV|H1|H2|H3|P|UL|OL)$/.test(P.tagName);
    if (border?.nonUniform || (border?.side && !supportedAccent)) m("error", P, "边框须四边一致，或为 div 和文字块的一条实线");
    const shadow = T(style, C);
    if (shadow?.spread) m("error", P, "box-shadow 不支持 spread");
    const elementPath = h(P);
    const shape = {type: "shape", name: P.tagName.toLowerCase(), path: elementPath, geom: N, radius, box,
      fill: B(style, C), line: border && !border.nonUniform && !border.side ? border : null, effects: shadow ? [shadow] : [], text};
    return supportedAccent ? {type: "group", name: "accent", path: elementPath, box, items: [shape, accentBorder(border, box, radius, elementPath)]} : shape;
  }`);
  replace(`var be = ne(P, V, R(N) ? "roundRect" : "rect");
          be.text = ue(P, [Se]), C.push(be);`, `C.push(ne(P, V, R(N) ? "roundRect" : "rect", ue(P, [Se])));`);
  return code;
}
