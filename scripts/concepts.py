"""Building blocks: small concepts that are defined once and reused in the definitions of terms.

Three kinds of building blocks:
  legal     definition quoted from a legal act (e.g. Art. 2 of a delegated regulation), with its ELI
  local     defined in this repository (concepts/<id>.md), when no other source has it
  external  taken from a published SKOS model (concepts/external/*.ttl), e.g. NAPCORE Core Concepts
            made with Ontologica; referred to as <prefix>:<slug of the English label>

Terms refer to building blocks in their front matter:
  composed_of: [closure, road-link, cc:competent-authority]   what the definition is built from
  broader:     [data-on-the-state-of-the-network]             generic (is-a) relation
and in text with [[id]] or [[id|shown text]]; [[...]] may also point to another term.
"""
import re
import unicodedata
from pathlib import Path

import yaml

FRONT = re.compile(r"\A---\s*\n(.*?)\n---\s*\n?(.*)\Z", re.S)
LINK = re.compile(r"\[\[([^\]|]+)(?:\|([^\]]+))?\]\]")
KINDS = {"legal": "Legal definition", "local": "Defined in this dictionary", "external": "Published SKOS model"}
EXTERNAL = {  # prefix -> (file, name of the source shown to readers)
    "cc": ("napcore-core-concepts-0.1.0.ttl", "NAPCORE Core Concepts 0.1.0 (Ontologica)"),
}
SKOS = "http://www.w3.org/2004/02/skos/core#"


def slug(s):
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")


def page_name(cid):
    return cid.replace(":", "-")


def load(root):
    """-> (concepts by id, errors). External concepts are read from Turtle with rdflib."""
    concepts, errors = {}, []
    folder = root / "concepts"
    if not folder.exists():
        return concepts, errors
    for f in sorted(folder.glob("*.md")):
        m = FRONT.match(f.read_text(encoding="utf-8"))
        if not m:
            errors.append(f"{f.name}: no YAML front matter")
            continue
        fm = yaml.safe_load(m.group(1)) or {}
        if fm.get("id") != f.stem:
            errors.append(f"concepts/{f.name}: id differs from the file name")
        if fm.get("kind") not in ("legal", "local"):
            errors.append(f"concepts/{f.name}: kind must be legal or local")
        if fm.get("kind") == "legal" and not (fm.get("legal") or {}).get("uri"):
            errors.append(f"concepts/{f.name}: a legal concept needs legal.uri (ELI)")
        fm["body"] = m.group(2).strip()
        concepts[fm["id"]] = fm
    try:
        import rdflib
    except ImportError:
        rdflib = None
    for prefix, (fname, source) in EXTERNAL.items():
        path = folder / "external" / fname
        if not path.exists():
            continue
        if rdflib is None:
            errors.append(f"rdflib is needed to read {fname}")
            continue
        g = rdflib.Graph()
        g.parse(path)
        S = rdflib.Namespace(SKOS)
        for c in g.subjects(rdflib.RDF.type, S.Concept):
            def en(p):
                vals = [str(o) for o in g.objects(c, p) if getattr(o, "language", None) == "en"]
                return vals[0] if vals else ""
            label = en(S.prefLabel)
            if not label:
                continue
            cid = f"{prefix}:{slug(label.split('(')[0])}"
            concepts[cid] = {"id": cid, "label": label, "definition": en(S.definition), "kind": "external",
                             "uri": str(c), "source": source, "body": en(S.scopeNote)}
    return concepts, errors


def validate(concepts, terms):
    """Check references in terms and concepts; return (errors, warnings)."""
    errors, warnings, used = [], [], set()
    term_ids = {t["fm"]["id"] for t in terms}
    for t in terms:
        fm = t["fm"]
        for key in ("composed_of", "broader"):
            for cid in fm.get(key) or []:
                used.add(cid)
                if cid not in concepts:
                    errors.append(f"{t['path']}: {key} refers to unknown building block '{cid}'")
        if fm.get("legal_definition") and fm["legal_definition"] not in concepts:
            errors.append(f"{t['path']}: unknown legal_definition '{fm['legal_definition']}'")
        for m in LINK.finditer(str(fm.get("definition", "")) + "\n" + t["body"]):
            ref = m.group(1).strip()
            used.add(ref)
            if ref not in concepts and ref not in term_ids:
                errors.append(f"{t['path']}: [[{ref}]] is neither a building block nor a term")
            elif ref in concepts and ref not in (fm.get("composed_of") or []) + (fm.get("broader") or []):
                warnings.append(f"{t['path']}: [[{ref}]] is linked in the text but not listed in composed_of")
    for cid, c in concepts.items():
        for key in ("broader", "part_of"):
            for ref in c.get(key) or []:
                used.add(ref)
                if ref not in concepts:
                    errors.append(f"concepts/{cid}.md: {key} refers to unknown building block '{ref}'")
        if c["kind"] != "external" and cid not in used:
            warnings.append(f"concepts/{cid}.md: building block is not used by any term")
    return errors, warnings


def used_by(concepts, terms):
    out = {cid: [] for cid in concepts}
    for t in terms:
        for key in ("composed_of", "broader"):
            for cid in t["fm"].get(key) or []:
                if cid in out and t not in out[cid]:
                    out[cid].append(t)
    return out


def link_text(text, concepts, term_folder, from_concepts=False):
    """Replace [[id]] / [[id|text]] by Markdown links (relative to a term page or a concept page)."""
    def rep(m):
        ref, shown = m.group(1).strip(), m.group(2)
        if ref in concepts:
            label = shown or concepts[ref]["label"]
            target = f"{page_name(ref)}.md" if from_concepts else f"../concepts/{page_name(ref)}.md"
            return f"[{label}]({target})"
        if ref in term_folder:
            label = shown or ref
            target = f"../{term_folder[ref]}/{ref}.md"
            return f"[{label}]({target})"
        return shown or ref
    return LINK.sub(rep, text)


def mermaid(t, concepts):
    fm = t["fm"]
    lines = ["```mermaid", "graph LR", f'  T["{fm["label"]}"]', "  classDef term fill:#f3f5fa,stroke:#0e3e9f,color:#001b57",
             "  classDef legal fill:#fff8dc,stroke:#c9a400", "  classDef external fill:#eef7ee,stroke:#4c8c4c",
             "  class T term"]
    for i, cid in enumerate(fm.get("broader") or []):
        c = concepts[cid]
        lines += [f'  B{i}["{c["label"]}"]', f"  T -. is a .-> B{i}", f"  class B{i} {c['kind']}",
                  f'  click B{i} "../../concepts/{page_name(cid)}/"']
    for i, cid in enumerate(fm.get("composed_of") or []):
        c = concepts[cid]
        lines += [f'  C{i}["{c["label"]}"]', f"  T --> C{i}", f"  class C{i} {c['kind']}",
                  f'  click C{i} "../../concepts/{page_name(cid)}/"']
    lines.append("```")
    return "\n".join(lines)


def composition(t, concepts, term_folder):
    """Section 'Built from' for a term page."""
    fm = t["fm"]
    if not (fm.get("composed_of") or fm.get("broader") or fm.get("legal_definition")):
        return ""
    out = ["## Built from", ""]
    if fm.get("legal_definition"):
        c = concepts[fm["legal_definition"]]
        out += [f'!!! quote "Legal definition – {c["legal"]["point"]} of {c["legal"]["act"]}"',
                f"    {c['definition']}", ""]
    out += ["| | Building block | Definition | Source |", "| --- | --- | --- | --- |"]
    rows = [("is a", cid) for cid in fm.get("broader") or []] + \
           [("uses", cid) for cid in fm.get("composed_of") or [] if cid != fm.get("legal_definition")]
    for rel, cid in rows:
        c = concepts[cid]
        src = source_text(c)
        out.append(f"| {rel} | [{c['label']}](../concepts/{page_name(cid)}.md) | "
                   f"{c['definition'].replace('|', '/')} | {src} |")
    out += ["", mermaid(t, concepts), ""]
    return "\n".join(out)


def source_text(c):
    if c["kind"] == "legal":
        return f"[{c['legal']['point']} {c['legal']['act'].replace('Delegated Regulation', 'DR')}]({c['legal']['uri']})"
    if c["kind"] == "external":
        return c["source"]
    return c.get("source") or "this dictionary"


def concept_pages(out_dir, concepts, terms, term_folder, banner=""):
    """Write concepts/<id>.md pages and an index; return navigation entries."""
    (out_dir / "concepts").mkdir(exist_ok=True)
    users = used_by(concepts, terms)
    shown = [cid for cid in concepts if concepts[cid]["kind"] != "external" or users[cid]]
    shown.sort(key=lambda c: concepts[c]["label"].lower())
    idx = ["# Building blocks\n", banner +
           "Small concepts that are defined once and reused in the definitions of terms. "
           "Legal definitions are quoted from the regulations; external ones come from published SKOS models.\n",
           "| Building block | Kind | Used by terms |", "| --- | --- | ---: |"]
    for cid in shown:
        c = concepts[cid]
        idx.append(f"| [{c['label']}]({page_name(cid)}.md) | {KINDS[c['kind']]} | {len(users[cid])} |")
        lines = [f"# {c['label']}\n", banner,
                 f'!!! abstract "Definition"\n    {link_text(c["definition"], concepts, term_folder, True)}\n',
                 f"| Property | Value |\n| --- | --- |\n| Kind | {KINDS[c['kind']]} |\n| Source | {source_text(c)} |"]
        if c["kind"] == "external":
            lines[-1] += f"\n| URI | <{c['uri']}> |"
        for key, title in (("broader", "Broader"), ("part_of", "Part of")):
            refs = c.get(key) or []
            if refs:
                lines[-1] += f"\n| {title} | " + ", ".join(f"[{concepts[r]['label']}]({page_name(r)}.md)" for r in refs) + " |"
        lines.append("")
        if c.get("figure"):
            lines.append(f"![{c['label']}](../{c['figure']})\n")
        if c.get("body"):
            lines.append(link_text(c["body"], concepts, term_folder, True) + "\n")
        if users[cid]:
            lines.append("## Used in\n")
            lines += [f"- [{t['fm']['label']}](../{t['folder']}/{t['fm']['id']}.md)" for t in users[cid]]
        (out_dir / "concepts" / f"{page_name(cid)}.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (out_dir / "concepts" / "index.md").write_text("\n".join(idx) + "\n", encoding="utf-8")
    return [f"concepts/{page_name(c)}.md" for c in shown]


def turtle(concepts, terms, base):
    """Triples for building blocks and for the relations of terms to them."""
    def uri(cid):
        c = concepts[cid]
        return c["uri"] if c["kind"] == "external" else f"{base}blocks/{cid}"
    esc = lambda s: str(s).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
    out = ["", "@prefix isothes: <http://purl.org/iso25964/skos-thes#> .",
           f"<{base}blocks> a skos:ConceptScheme ;", '    dct:title "ITS Data Dictionary – building blocks"@en .', ""]
    users = used_by(concepts, terms)
    for cid, c in concepts.items():
        if c["kind"] == "external" and not users[cid]:
            continue
        p = [f'skos:prefLabel "{esc(c["label"])}"@en', f'skos:definition "{esc(c["definition"])}"@en']
        if c["kind"] != "external":
            p.insert(0, f"skos:inScheme <{base}blocks>")
        if c["kind"] == "legal":
            p.append(f"dct:source <{c['legal']['uri']}>")
            p.append(f'skos:scopeNote "Quoted from {esc(c["legal"]["point"])} of {esc(c["legal"]["act"])}"@en')
        for r in c.get("broader") or []:
            p.append(f"skos:broader <{uri(r)}>")
        for r in c.get("part_of") or []:
            p.append(f"isothes:broaderPartitive <{uri(r)}>")
        out.append(f"<{uri(cid)}> a skos:Concept ;\n    " + " ;\n    ".join(p) + " .\n")
    for t in terms:
        fm = t["fm"]
        p = [f"skos:broader <{uri(r)}>" for r in fm.get("broader") or []]
        p += [f"skos:related <{uri(r)}>" for r in fm.get("composed_of") or []]
        if fm.get("legal"):
            p.append(f"dct:source <{fm['legal']['uri']}>")
        if p:
            out.append(f"<{base}{t['folder']}/{fm['id']}> " + " ;\n    ".join(p) + " .\n")
    return "\n".join(out)
