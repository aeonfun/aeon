// A value as a JavaScript literal that is safe to splice into code sent to the
// browser (Runtime.evaluate, preload scripts, generated fixture modules).
// JSON.stringify alone leaves "<", ">", "/" and the U+2028 / U+2029 line
// separators raw, so a string holding "</script>" or a line separator can still
// break out of the code it is spliced into. Escape those too.
const UNSAFE = { "<": "\\u003C", ">": "\\u003E", "/": "\\u002F", "\b": "\\b", "\f": "\\f", "\n": "\\n", "\r": "\\r", "\t": "\\t", "\0": "\\0", "\u2028": "\\u2028", "\u2029": "\\u2029" };

export function jsLiteral(value) {
  return String(JSON.stringify(value)).replace(/[<>\/\b\f\n\r\t\0\u2028\u2029]/g, (char) => UNSAFE[char]);
}
