//! Compile-time layout probes for `#[repr(C)]` return structs.
//!
//! Mirrors the ctypes checks: every field is `i64`, field order and
//! offsets are `index * 8`, the size is `fields * 8` and the alignment
//! matches `i64`. ABI wire names are matched by position only. Every
//! assertion panics with a unique `CCC_LAYOUT:<struct>:<part>` marker so
//! failures are identified without relying on compiler wording.

type Probe = (String, String);

fn layout_fields(name: &str) -> Option<&'static str> {
    let fields = match name {
        "CacheDetail" => "state uncached fresh",
        "CostPair" => "actual baseline",
        "ForkCounts" => "input cached output",
        "BatchCounts" => "input output cached written",
        "ReportPairs" => "codex_input codex_cached claude_input claude_cached",
        _ => return None,
    };
    Some(fields)
}

pub(super) fn probe_for(rendered: &str, wire: &str) -> Result<Option<Probe>, String> {
    let Some((_, name)) = rendered.rsplit_once(" -> ") else {
        return Err(format!("missing rendered ABI result: {rendered}"));
    };
    if name == "i64" {
        return Ok(None);
    }
    let Some((_, listed)) = wire.split_once('>') else {
        return Err(format!("missing ABI signature separator: {wire}"));
    };
    Ok(Some((name.to_owned(), probe(name, listed)?)))
}

fn assertion(check: &str, name: &str, part: &str) -> String {
    format!("    assert!({check}, \"CCC_LAYOUT:{name}:{part}\");\n")
}

pub(super) fn probe(name: &str, listed: &str) -> Result<String, String> {
    let Some(fields) = layout_fields(name) else {
        return Err(format!("unsupported return layout: {name}"));
    };
    let fields: Vec<&str> = fields.split_whitespace().collect();
    if listed.split(',').count() != fields.len() || listed.split(',').any(str::is_empty) {
        return Err(format!("{name} field count differs from {listed:?}"));
    }
    let count = fields.len();
    let size = count * 8;
    let mut text = String::from("\nconst _: () = {\n");
    text.push_str("    use ::core::mem::{align_of, offset_of, size_of};\n");
    let check = format!("size_of::<{name}>() == {size}");
    text.push_str(&assertion(&check, name, "size"));
    let check = format!("align_of::<{name}>() == align_of::<i64>()");
    text.push_str(&assertion(&check, name, "align"));
    let mut values = Vec::new();
    for (index, field) in fields.iter().enumerate() {
        let offset = index * 8;
        let check = format!("offset_of!({name}, {field}) == {offset}");
        text.push_str(&assertion(&check, name, &format!("offset:{field}")));
        values.push(format!("value.{field}"));
    }
    let values = values.join(", ");
    let body = format!("|value: &{name}| -> [i64; {count}] {{ [{values}] }}");
    let check = format!("}};\nconst _: fn(&{name}) -> [i64; {count}] = {body};\n");
    text.push_str(&check);
    Ok(text)
}
