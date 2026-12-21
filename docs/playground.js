// Browser port of ResultSeal's adapters (normalize.py), contract validation
// (models.Contract), and promotion rules (rules.py) for the GitHub Pages
// playground. tests/test_playground.py compares every JSON-compatible
// fixture and preset against Python under Node. Change both engines together.
"use strict";

const KINDS = ["http_json", "json", "yaml", "mcp", "stdio", "claim_only"];
const CLAIM_TYPES = ["found", "not_found", "read_complete", "effect_observed", "task_complete"];
const FRESHNESS_MODES = ["not_required", "source_version", "max_age_seconds"];
const CONTRACT_KEYS = [
  "$schema", "schema_version", "claim_type", "required_fields", "freshness", "min_source_version",
  "source_ref", "target_ref", "not_found_sentinel", "effect_evidence_required",
  "non_empty_fields", "required_values",
];
const REQUIRED_CONTRACT_KEYS = [
  "schema_version", "claim_type", "required_fields", "freshness", "source_ref", "target_ref",
];
const MCP_CONTENT_KEYS = new Set([
  "kind", "tool_name", "source_ref", "target_ref", "observation_id", "tool_call_id",
  "observed_at", "evidence_refs", "source_version", "metadata", "content", "text",
  "_meta", "result_type", "structured_content", "output_schema", "is_error",
]);

class InputError extends Error {
  constructor(code, message) {
    super(message);
    this.code = code;
  }
}

const isObject = (v) => v !== null && typeof v === "object" && !Array.isArray(v);
// JSON.parse collapses 200, 200.0 and 2e2 to one number. Only the first
// spelling represents a Python integer. Keep the distinction out of payloads.
const decimalFields = new WeakMap();
const integerField = (obj, key) => Number.isInteger(obj[key]) && !decimalFields.get(obj)?.has(key);
const has = (obj, key) => Object.prototype.hasOwnProperty.call(obj, key);
const validString = (v, max) => typeof v === "string" && v.length > 0 && Array.from(v).length <= max;
// Match Python str.lstrip(), including U+0085 and the four ASCII separators.
const stripLeft = (text) => text.replace(/^[\p{White_Space}\u001c-\u001f]+/u, "");

function parseDocument(text) {
  const limit = 131072;
  if (text.length > limit || new TextEncoder().encode(text).length > limit) {
    throw new InputError("LIMIT_EXCEEDED", "JSON input exceeds 128 KiB");
  }
  const value = JSON.parse(text);
  // Scan the validated text for duplicate keys and decimal or exponent
  // notation. The JSON decoder has already checked the complete numeric token.
  const objects = [];
  let next = value;
  const tokens = /("(?:\\.|[^"\\])*")(\s*:\s*(-?\d+[.eE])?)?|[{}]/g;
  for (const [token, quoted, colon, decimal] of text.matchAll(tokens)) {
    if (token === "{") {
      objects.push({ keys: new Set(), parent: next });
      next = null;
    } else if (token === "}") {
      objects.pop();
    } else if (colon) {
      const name = JSON.parse(quoted);
      const { keys, parent } = objects.at(-1);
      if (keys.has(name)) throw new SyntaxError("Duplicate key in JSON object");
      keys.add(name);
      next = isObject(parent) ? parent[name] : null;
      if (decimal && isObject(parent)) {
        if (!decimalFields.has(parent)) decimalFields.set(parent, new Set());
        decimalFields.get(parent).add(name);
      }
    }
  }
  return value;
}

// Mirror limits.walk_bounds for outer inputs and parsed JSON bodies.
function walkBounds(value) {
  let nodes = 0;
  function checkString(text) {
    if (Array.from(text).length > 16384) {
      throw new InputError("LIMIT_EXCEEDED", "string exceeds character limit");
    }
    // Unicode mode treats a valid surrogate pair as one code point outside this range.
    if (/[\uD800-\uDFFF]/u.test(text)) {
      throw new InputError("SCHEMA_INVALID", "strings must be valid UTF-8");
    }
  }
  function walk(item, depth) {
    if (depth > 32 || ++nodes > 4096) {
      throw new InputError("LIMIT_EXCEEDED", "document exceeds depth or node limits");
    }
    if (typeof item === "number" && !Number.isFinite(item)) {
      throw new InputError("SCHEMA_INVALID", "numbers must be finite");
    }
    if (typeof item === "string") checkString(item);
    if (Array.isArray(item)) {
      item.forEach((child) => walk(child, depth + 1));
    } else if (isObject(item)) {
      for (const [key, child] of Object.entries(item)) {
        if (++nodes > 4096) {
          throw new InputError("LIMIT_EXCEEDED", "object exceeds node limit");
        }
        checkString(key);
        walk(child, depth + 1);
      }
    }
  }
  walk(value, 1);
}

function fieldChecks(raw) {
  function names(key, fields) {
    if (!Array.isArray(fields) || fields.length > 64 || fields.some((f) => !validString(f, 256))) {
      throw new InputError("CONTRACT_INVALID", key + " needs up to 64 field names of 1..256 characters");
    }
    return fields;
  }
  const present = names("required_fields", raw.required_fields);
  const nonEmpty = names("non_empty_fields", has(raw, "non_empty_fields") ? raw.non_empty_fields : []);
  const values = has(raw, "required_values") ? raw.required_values : {};
  if (!isObject(values)) throw new InputError("CONTRACT_INVALID", "required_values must be an object");
  const exact = names("required_values", Object.keys(values));
  for (const value of Object.values(values)) {
    if (typeof value !== "boolean" && (!validString(value, 256) || !stripLeft(value))) {
      throw new InputError("CONTRACT_INVALID", "Expected a boolean or nonblank string of 1..256 characters");
    }
  }
  return { required: [...present, ...nonEmpty, ...exact], nonEmpty, values };
}

function loadContract(raw) {
  const invalid = (message) => new InputError("CONTRACT_INVALID", message);
  if (!isObject(raw)) throw invalid("contract must be an object");
  if (raw.schema_version !== "1") throw invalid("unsupported contract schema_version");
  const unknown = Object.keys(raw).filter((k) => !CONTRACT_KEYS.includes(k));
  if (unknown.length) throw invalid("unknown contract fields: " + unknown.sort().join(", "));
  if (has(raw, "$schema") && typeof raw.$schema !== "string") {
    throw invalid("field '$schema' must be a string");
  }
  const missing = REQUIRED_CONTRACT_KEYS.filter((k) => !has(raw, k));
  if (missing.length) throw invalid("missing contract fields: " + missing.sort().join(", "));

  const freshness = raw.freshness;
  if (!isObject(freshness)) throw invalid("freshness must be an object");
  if (Object.keys(freshness).some((k) => k !== "mode" && k !== "max_age_seconds")) {
    throw invalid("unknown freshness fields");
  }
  if (!FRESHNESS_MODES.includes(freshness.mode)) throw invalid("freshness.mode is not valid");
  const maxAge = freshness.max_age_seconds ?? null;
  if (maxAge !== null && !integerField(freshness, "max_age_seconds")) {
    throw invalid("max_age_seconds must be an integer or null");
  }
  if (!CLAIM_TYPES.includes(raw.claim_type)) throw invalid("claim_type is not a declared claim class");

  const optionalString = (key) => {
    const value = raw[key] ?? null;
    if (value !== null && !validString(value, 256)) throw invalid(`${key} must have 1..256 characters or be null`);
    return value;
  };
  const requiredString = (key) => {
    const value = raw[key];
    if (!validString(value, 1024)) throw invalid(`${key} must have 1..1024 characters`);
    return value;
  };
  const requiresEvidence = ["effect_observed", "task_complete"].includes(raw.claim_type);
  if (has(raw, "effect_evidence_required")) {
    if (typeof raw.effect_evidence_required !== "boolean") {
      throw invalid("effect_evidence_required must be boolean");
    }
    if (requiresEvidence && !raw.effect_evidence_required) {
      throw invalid("effect_evidence_required must be true for " + raw.claim_type);
    }
  }

  const contract = {
    claim_type: raw.claim_type,
    fields: fieldChecks(raw),
    freshness_mode: freshness.mode,
    max_age_seconds: maxAge,
    min_source_version: optionalString("min_source_version"),
    source_ref: requiredString("source_ref"),
    target_ref: requiredString("target_ref"),
    not_found_sentinel: optionalString("not_found_sentinel"),
    requiresEvidence,
  };
  if (maxAge !== null && (maxAge < 0 || maxAge > 31536000)) throw invalid("max_age_seconds must be 0..31536000");
  if (contract.freshness_mode === "max_age_seconds" && maxAge === null) {
    throw invalid("max_age_seconds is required when mode is max_age_seconds");
  }
  if (contract.freshness_mode !== "max_age_seconds" && maxAge !== null) {
    throw invalid("max_age_seconds is only valid when mode is max_age_seconds");
  }
  if (contract.freshness_mode === "source_version" && !contract.min_source_version) {
    throw invalid("min_source_version is required when mode is source_version");
  }
  return contract;
}

function inferKind(raw) {
  if (raw.kind !== undefined && raw.kind !== null) {
    if (!KINDS.includes(raw.kind)) throw new InputError("SCHEMA_INVALID", "unknown input kind");
    return raw.kind;
  }
  const mcpKeys = ["structuredContent", "isError", "outputSchema", "resultType"];
  if (mcpKeys.some((k) => has(raw, k))) return "mcp";
  if (Array.isArray(raw.content) && Object.keys(raw).every((k) => MCP_CONTENT_KEYS.has(k)) &&
      raw.content.every((block) => isObject(block) && typeof block.type === "string")) return "mcp";
  if (["exit_code", "stdout", "stderr"].some((k) => has(raw, k))) return "stdio";
  if (has(raw, "status_code")) return "http_json";
  return "json";
}

function mcpContentText(content) {
  if (content === undefined) return null;
  if (!Array.isArray(content)) throw new InputError("SCHEMA_INVALID", "MCP content must be an array");
  const parts = [];
  for (const block of content) {
    if (!isObject(block) || typeof block.type !== "string" || !stripLeft(block.type)) {
      throw new InputError("SCHEMA_INVALID", "Each MCP block needs a nonblank type");
    }
    if (block.type !== "text") continue;
    if (typeof block.text !== "string") {
      throw new InputError("SCHEMA_INVALID", "An MCP text block needs a string text field");
    }
    parts.push(block.text);
  }
  return parts.length ? parts.join("\n") : null;
}

function missingSchemaFields(schema, payload) {
  if (schema === undefined) return false;
  if (!isObject(schema)) throw new InputError("SCHEMA_INVALID", "outputSchema must be an object");
  const required = has(schema, "required") ? schema.required : [];
  if (!Array.isArray(required) || required.some((name) => typeof name !== "string")) {
    throw new InputError("SCHEMA_INVALID", "outputSchema.required must be an array of strings");
  }
  return required.some((name) => !isObject(payload) || !has(payload, name));
}

function mcpConflict(raw) {
  for (const key of ["isError", "is_error"]) {
    if (has(raw, key) && typeof raw[key] !== "boolean") {
      throw new InputError("SCHEMA_INVALID", "MCP isError must be a boolean");
    }
  }
  // Legacy calls omit the result type. A new type needs explicit support.
  let conflict = raw.isError === true || raw.is_error === true;
  for (const key of ["resultType", "result_type"]) {
    if (!has(raw, key)) continue;
    if (typeof raw[key] !== "string") {
      throw new InputError("SCHEMA_INVALID", "MCP resultType must be a string");
    }
    if (raw[key] !== "complete") conflict = true;
  }
  return conflict;
}

function mcpPayload(raw, metadata) {
  if (has(raw, "structuredContent") && has(raw, "structured_content")) {
    throw new InputError("SCHEMA_INVALID", "supply only one structured content field");
  }
  if (has(raw, "outputSchema") && has(raw, "output_schema")) {
    throw new InputError("SCHEMA_INVALID", "supply only one output schema");
  }
  if (has(raw, "text") && typeof raw.text !== "string") {
    throw new InputError("SCHEMA_INVALID", "MCP text must be a string");
  }
  if (mcpConflict(raw)) metadata.protocol_conflict = true;
  const contentText = mcpContentText(raw.content);
  let payload = raw.structuredContent ?? raw.structured_content ?? null;
  if (payload === null) {
    payload = raw.text ?? contentText;
    if (!metadata.protocol_conflict && payload && /^[\[{]/u.test(stripLeft(payload))) {
      const [document, failed] = parseBody(payload);
      if (failed) throw new InputError("PARSE_FAILED", "invalid JSON in MCP text");
      payload = document;
    }
  }
  const schema = has(raw, "outputSchema") ? raw.outputSchema : raw.output_schema;
  if (missingSchemaFields(schema, payload)) metadata.missing_schema_fields = true;
  return payload;
}

// Returns [payload, parseFailed]; mirrors normalize._parse_body.
function parseBody(body) {
  if (body === undefined || body === null || body === "") return [null, false];
  if (typeof body === "string") {
    let parsed;
    try {
      parsed = parseDocument(body);
    } catch (err) {
      if (!(err instanceof SyntaxError)) throw err;
      return [null, true];
    }
    walkBounds(parsed);
    return [parsed, false];
  }
  if (typeof body === "object" || typeof body === "number" || typeof body === "boolean") return [body, false];
  return [null, true];
}

function normalize(raw, nowIso) {
  if (!isObject(raw)) throw new InputError("SCHEMA_INVALID", "tool result must be an object");
  const kind = inferKind(raw);
  const extra = {};
  let transport = "transported";
  let truth = "observed";
  let payload = null;
  let defaults = {};

  if (kind === "http_json") {
    if (!integerField(raw, "status_code")) throw new InputError("SCHEMA_INVALID", "status_code must be an integer");
    if (has(raw, "response_target") && has(raw, "target_ref") && raw.target_ref !== raw.response_target) {
      throw new InputError("SCHEMA_INVALID", "target_ref conflicts with response_target");
    }
    if (!has(raw, "target_ref")) {
      if (has(raw, "response_target")) raw = { ...raw, target_ref: raw.response_target };
      else if (has(raw, "request_target")) raw = { ...raw, target_ref: raw.request_target };
    }
    if (raw.status_code >= 200 && raw.status_code < 400) {
      const [parsed, failed] = parseBody(raw.body);
      payload = parsed;
      truth = failed ? "parse_error" : "observed";
    } else {
      transport = "transport_error";
      truth = "unknown";
    }
  } else if (kind === "json") {
    const [parsed, failed] = parseBody(raw.body);
    payload = parsed;
    truth = failed ? "parse_error" : "observed";
  } else if (kind === "yaml") {
    throw new InputError("SCHEMA_INVALID", "kind: yaml inputs need the CLI; the playground parses JSON only");
  } else if (kind === "mcp") {
    payload = mcpPayload(raw, extra);
  } else if (kind === "stdio") {
    if (!integerField(raw, "exit_code")) throw new InputError("SCHEMA_INVALID", "exit_code must be an integer");
    if (typeof raw.command === "string") extra.command = raw.command;
    const stdout = raw.stdout;
    if (raw.exit_code !== 0) {
      transport = "transport_error";
      truth = "unknown";
    } else if (raw.output_format === "json" && typeof stdout === "string") {
      const [parsed, failed] = parseBody(stdout);
      payload = parsed;
      truth = failed ? "parse_error" : "observed";
    } else if (typeof stdout === "string" && stdout) {
      payload = stdout;
    } else if (stdout !== null && typeof stdout === "object") {
      payload = stdout;
    }
  } else if (kind === "claim_only") {
    if (typeof raw.claim === "string") extra.claimed_text = raw.claim.slice(0, 200);
    transport = "attempted";
    truth = "unknown";
    defaults = { source_ref: "local://claim", target_ref: "unknown-target" };
  }

  const sourceRef = raw.source_ref ?? defaults.source_ref ?? null;
  const targetRef = raw.target_ref ?? defaults.target_ref ?? null;
  if (!validString(sourceRef, 1024) || !validString(targetRef, 1024)) {
    throw new InputError("SCHEMA_INVALID", "source_ref and target_ref must have 1..1024 characters");
  }
  if (!validString(raw.tool_name ?? "unspecified-tool", 256)) {
    throw new InputError("SCHEMA_INVALID", "tool_name must have 1..256 characters");
  }
  for (const key of ["observation_id", "tool_call_id"]) {
    if (typeof raw[key] === "string" && !validString(raw[key], 256)) {
      throw new InputError("SCHEMA_INVALID", key + " must have 1..256 characters");
    }
  }
  const evidence = raw.evidence_refs ?? [];
  if (!Array.isArray(evidence) || evidence.length > 64 ||
      evidence.some((e) => !validString(e, 2048) || !stripLeft(e))) {
    throw new InputError("SCHEMA_INVALID", "Expected up to 64 nonblank evidence references of at most 2048 characters");
  }
  const sourceVersion = raw.source_version ?? null;
  if (sourceVersion !== null && !validString(sourceVersion, 256)) {
    throw new InputError("SCHEMA_INVALID", "source_version must have 1..256 characters or be null");
  }
  const observedAt = has(raw, "observed_at") ? raw.observed_at : nowIso;
  if (!validString(observedAt, 64)) {
    throw new InputError("SCHEMA_INVALID", "observed_at must be an ISO-8601 string");
  }
  const metadata = Object.create(null);
  metadata.input_kind = kind;
  if (isObject(raw.metadata)) {
    for (const [key, value] of Object.entries(raw.metadata)) {
      if (value === null || typeof value !== "object") metadata[key] = value;
    }
  }
  Object.assign(metadata, extra);
  if (Object.keys(metadata).length > 64) {
    throw new InputError("SCHEMA_INVALID", "metadata exceeds 64 properties");
  }

  const envelope = {
    transport_state: transport,
    truth_state: truth,
    source_ref: sourceRef,
    target_ref: targetRef,
    evidence_refs: evidence,
    source_version: sourceVersion,
    observed_at: observedAt,
    metadata,
  };
  return { envelope, payload };
}

// Match the Unicode 18.0 decimal sets in rules.py even on older browsers.
const DECIMAL_ZEROS = [
  0x0030, 0x0660, 0x06F0, 0x07C0, 0x0966, 0x09E6, 0x0A66, 0x0AE6, 0x0B66,
  0x0BE6, 0x0C66, 0x0CE6, 0x0D66, 0x0DE6, 0x0E50, 0x0ED0, 0x0F20, 0x1040,
  0x1090, 0x17E0, 0x1810, 0x1946, 0x19D0, 0x1A80, 0x1A90, 0x1B50, 0x1BB0,
  0x1C40, 0x1C50, 0xA620, 0xA8D0, 0xA900, 0xA9D0, 0xA9F0, 0xAA50, 0xABF0,
  0xFF10, 0x104A0, 0x10D30, 0x10D40, 0x11066, 0x110F0, 0x11136, 0x111D0, 0x112F0,
  0x11450, 0x114D0, 0x11650, 0x116C0, 0x116D0, 0x116DA, 0x11730, 0x118E0, 0x11950,
  0x11BF0, 0x11C50, 0x11D50, 0x11DA0, 0x11DE0, 0x11F50, 0x16130, 0x16A60, 0x16AC0,
  0x16B50, 0x16D70, 0x1CCF0, 0x1D7CE, 0x1D7D8, 0x1D7E2, 0x1D7EC, 0x1D7F6, 0x1E140,
  0x1E2F0, 0x1E4F0, 0x1E5F1, 0x1E950, 0x1FBF0,
];
const VERSION_DIGITS = new Map();
for (const zero of DECIMAL_ZEROS) {
  for (let digit = 0; digit < 10; digit++) {
    VERSION_DIGITS.set(String.fromCodePoint(zero + digit), digit);
  }
}

function versionRuns(value) {
  const runs = [];
  for (const char of value) {
    const numeric = VERSION_DIGITS.has(char);
    let run = runs.at(-1);
    if (!run || run.numeric !== numeric) {
      run = { numeric, text: "" };
      runs.push(run);
    }
    run.text += char;
  }
  return runs;
}

function decimalValue(run) {
  return BigInt(Array.from(run, char => VERSION_DIGITS.get(char)).join(""));
}

function compareText(left, right) {
  // Python compares Unicode code points. JS string ordering uses UTF-16 units.
  const a = Array.from(left, (ch) => ch.codePointAt(0));
  const b = Array.from(right, (ch) => ch.codePointAt(0));
  for (let i = 0; i < Math.min(a.length, b.length); i++) {
    if (a[i] !== b[i]) return a[i] - b[i];
  }
  return a.length - b.length;
}

function naturalCompare(left, right) {
  const a = versionRuns(left);
  const b = versionRuns(right);
  for (let i = 0; i < Math.min(a.length, b.length); i++) {
    if (a[i].text === b[i].text) continue;
    if (a[i].numeric && b[i].numeric) {
      const x = decimalValue(a[i].text);
      const y = decimalValue(b[i].text);
      if (x !== y) return x < y ? -1 : 1;
    } else {
      return compareText(a[i].text, b[i].text);
    }
  }
  if (a.length !== b.length) return a.length < b.length ? -1 : 1;
  return 0;
}

// Local time and UTC offset both accept HH, HHMM[SS] or HH:MM[:SS].
function clockSeconds(value, requireSeconds = false) {
  const match = /^([01]\d|2[0-3])(?:(:?)([0-5]\d)(?:\2([0-5]\d))?)?$/.exec(value);
  if (!match || (requireSeconds && !match[4])) return null;
  const [, hours, , minutes = "0", seconds = "0"] = match;
  return Number(hours) * 3600 + Number(minutes) * 60 + Number(seconds);
}

function parseTimestamp(value) {
  const timestamp = /^(\d{4})(-?)(\d{2})\2(\d{2})[Tt ]([\d:]+)(?:[.,](\d{1,6})0*)?(Z|[+-][\d:]+)$/;
  const match = timestamp.exec(value);
  if (!match) return null;
  const [, year, , month, dateOfMonth, time, fraction = "", zone] = match;
  const day = year + "-" + month + "-" + dateOfMonth;
  // Date silently rolls February 30 into March.
  const date = new Date(day);
  if (year === "0000" || Number.isNaN(date.getTime()) ||
      !date.toISOString().startsWith(day)) return null;
  const local = clockSeconds(time, fraction !== "");
  const offset = zone === "Z" ? 0 : clockSeconds(zone.slice(1));
  if (local === null || offset === null) return null;
  const utc = local - (zone.startsWith("-") ? -offset : offset);
  const ms = date.getTime() + utc * 1000;
  return BigInt(ms) * 1000n + BigInt(fraction.padEnd(6, "0"));
}

const unusable = (p) =>
  p === null || (typeof p === "string" && !stripLeft(p)) ||
  (Array.isArray(p) && p.length === 0) || (isObject(p) && Object.keys(p).length === 0);

function sentinelMatched(payload, sentinel) {
  if (sentinel === null) return false;
  if (payload === sentinel) return true;
  return isObject(payload) && Object.values(payload).some((v) => v === sentinel);
}

const verdict = (decision, truth_state, reason_codes) => ({ decision, truth_state, reason_codes });

function evaluate(envelope, payload, contract, nowMs) {
  const blocked = (truth, ...codes) => verdict("blocked", truth, codes);
  if (envelope.transport_state === "attempted" || envelope.transport_state === "dispatched") {
    return blocked("unknown", "NO_DISPATCH");
  }
  if (envelope.transport_state === "transport_error") return blocked("unknown", "TRANSPORT_FAILED");
  if (envelope.truth_state === "parse_error") return blocked("parse_error", "PARSE_FAILED");
  if (envelope.metadata.protocol_conflict === true) return blocked("unknown", "PROTOCOL_CONFLICT");

  if (unusable(payload)) return blocked("empty", "EMPTY_WITHOUT_NOT_FOUND_SENTINEL");
  if (contract.claim_type === "not_found" && !sentinelMatched(payload, contract.not_found_sentinel)) {
    return blocked("observed", "EMPTY_WITHOUT_NOT_FOUND_SENTINEL");
  }

  const identity = [];
  if (envelope.source_ref !== contract.source_ref) identity.push("SOURCE_MISMATCH");
  if (envelope.target_ref !== contract.target_ref) identity.push("TARGET_MISMATCH");
  if (identity.length) return blocked("source_mismatch", ...identity);

  if (contract.freshness_mode === "source_version") {
    if (!envelope.source_version) return blocked("unknown", "MISSING_REQUIRED_FIELD", "STALE_OBSERVATION");
    if (naturalCompare(envelope.source_version, contract.min_source_version) < 0) {
      return blocked("stale", "STALE_OBSERVATION");
    }
  } else if (contract.freshness_mode === "max_age_seconds") {
    const observedUs = parseTimestamp(envelope.observed_at);
    if (observedUs === null) return blocked("unknown", "SCHEMA_INVALID");
    const ageUs = BigInt(nowMs) * 1000n - observedUs;
    if (ageUs < 0n || ageUs > BigInt(contract.max_age_seconds) * 1000000n) {
      return blocked("stale", "STALE_OBSERVATION");
    }
  }

  const { required, nonEmpty, values } = contract.fields;
  if (has(envelope.metadata, "missing_schema_fields") ||
      required.some((name) => !isObject(payload) || !has(payload, name))) {
    return blocked("partial", "MISSING_REQUIRED_FIELD");
  }
  if (nonEmpty.some((name) => unusable(payload[name]))) {
    return blocked("partial", "EMPTY_REQUIRED_FIELD");
  }
  if (Object.entries(values).some(([name, value]) => payload[name] !== value)) {
    return blocked("partial", "REQUIRED_VALUE_MISMATCH");
  }
  if (contract.requiresEvidence && envelope.evidence_refs.length === 0) {
    return blocked("unverified_effect", "UNVERIFIED_EFFECT");
  }
  const sealedTruth = contract.claim_type === "not_found" ? "not_found" : "sealed";
  return verdict("sealed", sealedTruth, ["SEALED_WITH_REQUIRED_EVIDENCE"]);
}

// The editor handles parse errors before passing documents to the evaluator.
function evaluateObservation(raw, rawContract, now = new Date()) {
  try {
    walkBounds(raw);
    walkBounds(rawContract);
    const contract = loadContract(rawContract);
    const { envelope, payload } = normalize(raw, now.toISOString());
    return evaluate(envelope, payload, contract, now.getTime());
  } catch (err) {
    if (err instanceof InputError) return { error: err.code, message: err.message };
    throw err;
  }
}

function shippingExample(revision, expect) {
  return {
    label: "Order 991 · revision " + revision,
    expect,
    raw: {
      kind: "json",
      source_ref: "cache://orders",
      target_ref: "order:991",
      source_version: "revision-" + revision,
      body: { order_id: "991", status: "shipped" },
    },
    contract: {
      schema_version: "1",
      claim_type: "read_complete",
      required_fields: [],
      required_values: { order_id: "991", status: "shipped" },
      freshness: { mode: "source_version" },
      min_source_version: "revision-12",
      source_ref: "cache://orders",
      target_ref: "order:991",
    },
  };
}

const PRESETS = {
  stale_revision: shippingExample(9, "blocked"),
  fresh_revision: shippingExample(12, "sealed"),
  orders_first_page: {
    label: "Order list with another page",
    expect: "blocked",
    raw: {
      kind: "json",
      source_ref: "api://orders",
      target_ref: "orders:list",
      body: { items: [{ id: "1" }], has_more: true, next_cursor: "abc" },
    },
    contract: {
      schema_version: "1",
      claim_type: "read_complete",
      required_fields: ["items"],
      required_values: { has_more: false },
      freshness: { mode: "not_required" },
      source_ref: "api://orders",
      target_ref: "orders:list",
    },
  },
  task_running: {
    label: "Job still running",
    expect: "blocked",
    raw: {
      kind: "http_json",
      status_code: 200,
      source_ref: "api://exports",
      target_ref: "job:27",
      evidence_refs: ["audit://jobs/27/poll/3"],
      body: { job_id: "27", status: "running" },
    },
    contract: {
      schema_version: "1",
      claim_type: "task_complete",
      required_fields: [],
      required_values: { status: "done", job_id: "27" },
      freshness: { mode: "not_required" },
      source_ref: "api://exports",
      target_ref: "job:27",
    },
  },
  mcp_text: {
    label: "Customer in MCP text",
    expect: "sealed",
    raw: {
      kind: "mcp",
      source_ref: "mcp://crm",
      target_ref: "customer:42",
      content: [{ type: "text", text: '{"customer_id":"42","name":"Ada"}' }],
    },
    contract: {
      schema_version: "1",
      claim_type: "found",
      required_fields: [],
      non_empty_fields: ["name"],
      required_values: { customer_id: "42" },
      freshness: { mode: "not_required" },
      source_ref: "mcp://crm",
      target_ref: "customer:42",
    },
  },
  empty_sql: {
    label: "Empty SQL result",
    expect: "blocked",
    raw: {
      kind: "json",
      source_ref: "db://users",
      target_ref: "users:email:alice@example.com",
      tool_name: "sql_query",
      body: [],
    },
    contract: {
      schema_version: "1",
      claim_type: "found",
      required_fields: ["user_id", "email"],
      freshness: { mode: "not_required" },
      source_ref: "db://users",
      target_ref: "users:email:alice@example.com",
    },
  },
  valid_mcp: {
    label: "Complete MCP result",
    expect: "sealed",
    raw: {
      source_ref: "mcp://crm-server",
      target_ref: "customer:42",
      tool_name: "get_customer",
      structuredContent: { customer_id: "42", name: "Ada Lovelace", status: "active" },
      outputSchema: { type: "object", required: ["customer_id", "name"] },
      isError: false,
    },
    contract: {
      schema_version: "1",
      claim_type: "read_complete",
      required_fields: ["customer_id", "name"],
      freshness: { mode: "not_required" },
      source_ref: "mcp://crm-server",
      target_ref: "customer:42",
    },
  },
  http_empty: {
    label: "HTTP 200, empty body",
    expect: "blocked",
    raw: {
      kind: "http_json",
      status_code: 200,
      source_ref: "https://api.crm.internal/v1",
      target_ref: "customer:42",
      body: "",
    },
    contract: {
      schema_version: "1",
      claim_type: "not_found",
      required_fields: [],
      freshness: { mode: "not_required" },
      source_ref: "https://api.crm.internal/v1",
      target_ref: "customer:42",
      not_found_sentinel: "NOT_FOUND",
    },
  },
  http_404: {
    label: "HTTP 404 with error body",
    expect: "blocked",
    raw: {
      kind: "http_json",
      status_code: 404,
      source_ref: "https://api.crm.internal/v1",
      target_ref: "customer:42",
      body: { error: "not_found", message: "Customer 42 not found" },
    },
    contract: {
      schema_version: "1",
      claim_type: "not_found",
      required_fields: [],
      freshness: { mode: "not_required" },
      source_ref: "https://api.crm.internal/v1",
      target_ref: "customer:42",
      not_found_sentinel: "not_found",
    },
  },
  mcp_error: {
    label: "MCP isError with text",
    expect: "blocked",
    raw: {
      kind: "mcp",
      source_ref: "mcp://tools",
      target_ref: "user:admin",
      isError: true,
      text: "Permission denied",
    },
    contract: {
      schema_version: "1",
      claim_type: "found",
      required_fields: [],
      freshness: { mode: "not_required" },
      source_ref: "mcp://tools",
      target_ref: "user:admin",
    },
  },
  sentinel_found: {
    label: "Explicit not-found sentinel",
    expect: "sealed",
    raw: {
      kind: "http_json",
      status_code: 200,
      source_ref: "fixture://directory",
      target_ref: "customer:42",
      body: { status: "NOT_FOUND" },
    },
    contract: {
      schema_version: "1",
      claim_type: "not_found",
      required_fields: [],
      required_values: { status: "NOT_FOUND" },
      freshness: { mode: "not_required" },
      source_ref: "fixture://directory",
      target_ref: "customer:42",
      not_found_sentinel: "NOT_FOUND",
    },
  },
  slack_ok_false: {
    label: "Slack HTTP 200 ok: false",
    expect: "blocked",
    raw: {
      kind: "http_json",
      status_code: 200,
      source_ref: "slack://conversations.info",
      target_ref: "channel:C0123",
      tool_name: "slack_conversations_info",
      body: { ok: false, error: "channel_not_found" },
    },
    contract: {
      schema_version: "1",
      claim_type: "found",
      required_fields: ["channel"],
      freshness: { mode: "not_required" },
      source_ref: "slack://conversations.info",
      target_ref: "channel:C0123",
    },
  },
  graphql_error_200: {
    label: "GraphQL HTTP 200 errors",
    expect: "blocked",
    raw: {
      kind: "json",
      source_ref: "fixture://graphql",
      target_ref: "users:id:42",
      tool_name: "graphql_query",
      body: { data: null, errors: [{ message: "User not found" }] },
    },
    contract: {
      schema_version: "1",
      claim_type: "found",
      required_fields: [],
      non_empty_fields: ["data"],
      freshness: { mode: "not_required" },
      source_ref: "fixture://graphql",
      target_ref: "users:id:42",
    },
  },
  dynamodb_empty: {
    label: "DynamoDB empty Query",
    expect: "blocked",
    raw: {
      kind: "json",
      source_ref: "aws://dynamodb/customers",
      target_ref: "customer:42",
      tool_name: "dynamodb_query",
      body: { Items: [], Count: 0, ScannedCount: 0 },
    },
    contract: {
      schema_version: "1",
      claim_type: "found",
      required_fields: ["Count"],
      non_empty_fields: ["Items"],
      freshness: { mode: "not_required" },
      source_ref: "aws://dynamodb/customers",
      target_ref: "customer:42",
    },
  },
  stripe_empty_list: {
    label: "Stripe empty customer list",
    expect: "blocked",
    raw: {
      kind: "http_json",
      status_code: 200,
      source_ref: "stripe://v1/customers",
      target_ref: "customer:ada@example.com",
      tool_name: "stripe_list_customers",
      body: {
        object: "list",
        data: [],
        has_more: false,
        url: "/v1/customers",
      },
    },
    contract: {
      schema_version: "1",
      claim_type: "found",
      required_fields: [],
      non_empty_fields: ["data"],
      required_values: { object: "list" },
      freshness: { mode: "not_required" },
      source_ref: "stripe://v1/customers",
      target_ref: "customer:ada@example.com",
    },
  },
  redis_nil: {
    label: "Redis GET nil miss",
    expect: "blocked",
    raw: {
      kind: "json",
      source_ref: "redis://sessions",
      target_ref: "session:42",
      tool_name: "redis_get",
      body: null,
    },
    contract: {
      schema_version: "1",
      claim_type: "not_found",
      required_fields: [],
      freshness: { mode: "not_required" },
      source_ref: "redis://sessions",
      target_ref: "session:42",
      not_found_sentinel: "NOT_FOUND",
    },
  },
};

function isVerdictStale(lastEvaluated, currentRaw, currentContract) {
  if (!lastEvaluated) return false;
  return currentRaw !== lastEvaluated.raw || currentContract !== lastEvaluated.contract;
}

if (typeof module !== "undefined") {
  module.exports = { evaluateObservation, parseDocument, PRESETS, isVerdictStale };
}
