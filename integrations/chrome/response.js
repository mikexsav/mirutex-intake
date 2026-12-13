// Preserve original bytes for the server's duplicate-key check. Never rewrite
// typographic quotes in a reference or extract a partial, unfinished array.
function extractCoworkEvidence(text) {
  const starts = /\{\s*"evidence"\s*:\s*\[|\[\s*\{\s*"(?:field|source|reference|value)"\s*:/g;
  let hit;
  while ((hit = starts.exec(text))) {
    const start = hit.index;
    let depth = 0, quoted = false, escaped = false;
    for (let i = start; i < text.length; i++) {
      if (i - start >= 240000) throw Error("Ответ GigaCowork превышает допустимый размер.");
      const ch = text[i];
      if (quoted) {
        if (escaped) escaped = false;
        else if (ch === "\\") escaped = true;
        else if (ch === '"') quoted = false;
        continue;
      }
      if (ch === '"') quoted = true;
      if (ch === "{" || ch === "[") depth++;
      if (ch === "}" || ch === "]") depth--;
      if (depth) continue;
      starts.lastIndex = i + 1;
      const raw = text.slice(start, i + 1);
      let value;
      try { value = JSON.parse(raw); }
      catch { break; } // The task prompt contains an illustrative placeholder.
      const rows = Array.isArray(value) ? value : value.evidence;
      if (!Array.isArray(rows) || !rows.length) break;
      return Array.isArray(value) ? '{"evidence":' + raw + '}' : raw;
    }
    if (depth) return null;
  }
  return null;
}
if (typeof module !== "undefined") module.exports = extractCoworkEvidence;
