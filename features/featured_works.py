#!/usr/bin/env python3
"""
featured_works.py - catalogue of the works featured by the Blockchain Multi
Industrial Service Center (BlockchainIndustrialPlatform).

Place this file in  <project root>/features/  and run:

    python features/featured_works.py              # writes the three files below
    python features/featured_works.py --root PATH  # project root, if elsewhere
    python features/featured_works.py --list       # print the catalogue only

It checks which files and folders of each featured work exist, records the
SHA-256 of the main files (so a citation can point at an exact version), and
writes into this folder:

    FEATURED_WORKS.md     readable catalogue
    featured_works.json   machine-readable catalogue (with hashes)
    featured_works.bib    one BibTeX @misc entry per work, ready to cite

Standard library only (Python 3.8+).

To feature another work, add one entry to FEATURED below. Edit the TITLE,
SUMMARY, URL and DOI fields: the defaults are placeholders derived from the
folder names, not claims about the published papers.
"""
import argparse
import datetime as dt
import hashlib
import json
import re
from pathlib import Path

CENTER = "Blockchain Multi Industrial Service Center"
AUTHORS = "Danso, Samuel Akwasi"          # BibTeX style; join several with " and "
INSTITUTION = "Ghana Communication Technology University, Accra, Ghana"

# key        : short id used in BibTeX keys
# title      : edit to the paper / project title
# summary    : one line, edit freely
# main       : files that define the work (hashed)  - paths relative to project root
# folders    : folders holding its results / figures / contracts
FEATURED = [
    dict(key="passchain", title="PassChain",
         summary="Cloud-deployed blockchain service with validator and chart generator.",
         main=["passchain_cloud/passchain_cloud_service.js",
               "passchain_cloud/passchain_cloud_validator.js",
               "python/passchaintransmission.py", "passchaintest.txt"],
         folders=["passchain_cloud", "contracts/passchain"]),
    dict(key="n2n", title="N2N routing protocol",
         summary="Smart-contract based routing (ABATL translation, registries, sequence path router).",
         main=["n2ncontract/SequencePathRouter.sol", "n2ncontract/NIDRegistry.sol",
               "python/sequencerouterpath.py", "python/test_n2n_routing.py"],
         folders=["n2ncontract", "N2N_Protocol_Plots", "n2n_routing_graphs",
                  "n2n_ris_experiment_results"]),
    dict(key="sbcp", title="SBCP",
         summary="Consensus protocol implementation, benchmarks and validation.",
         main=["python/SBCPCore.py", "python/SBCPConsensus.py", "python/SBCPValid.py",
               "python/sbcp_enhanced_experiment.py"],
         folders=["sbcp_proof_results", "sbcp_validation_results", "enhanced_sbcp_results"]),
    dict(key="strebacom", title="StreBaCoM",
         summary="Cloud and local validators with Byzantine and comparative benchmarks.",
         main=["strebacom_cloud_validator.py", "strebacom_local_validator.py",
               "strebacom_cloud_config.py"],
         folders=["strebacom_cloud", "strebacom_experiment_results",
                  "strebacom_benchmark_results", "enhanced_strebacom_results"]),
    dict(key="pays", title="PAYS",
         summary="Cross-chain validation results, robustness analysis and manuscript.",
         main=["pays_results/summary.md", "pays_results/pays_validation.json",
               "pays_results/robustness.md", "PAYS_ESWA_manuscript.pdf"],
         folders=["pays_results", "pays_analysis_charts"]),
    dict(key="aunet", title="AUNet",
         summary="Validation and benchmark comparison with journal submission sources.",
         main=["python/Aunet Validation.py", "python/Aunet Benchmark Comparison.py",
               "Claude outputs/AUNet_TNSM_Main.tex"],
         folders=["python/aunet", "python/Aunet Result Figures"]),
    dict(key="revchain", title="RevChain",
         summary="Experiment sessions and plotting scripts.",
         main=["python/revchain_plots.py"],
         folders=["revchain-results", "results"]),
    dict(key="bcadn", title="BCADN",
         summary="Blockchain-assisted network model, contracts and integration with N2N.",
         main=["python/BCADN.py", "workingBCADNScript.txt"],
         folders=["contracts/BCADN", "results/bcadn_analysis", "results/n2n_bcadn_integration"]),
    dict(key="climate", title="Climate regulation on blockchain",
         summary="Climate regulation contract, experiments and renewal-theory comparison figures.",
         main=["contracts/ClimateRegulationContract.sol", "python/climatevisualization.py",
               "WorkingClimate.txt"],
         folders=["contracts/climate", "climate_experiment_results",
                  "climate_analysis_figures", "climate_regulation_graphs",
                  "renewal_vs_bcprp_comparison"]),
    dict(key="energygrid", title="Energy grid on blockchain",
         summary="Grid feeder and time-weighted validation with on-chain gas results.",
         main=["python/energygrid1.py", "python/energygrid2.py", "grid_feeder_results.json"],
         folders=["contracts/energygrid", "contractresults/EnergyGridContractResults", "figs"]),
    dict(key="uncertainty", title="Uncertainty smart contracts",
         summary="Uncertainty analytics scripts and contracts.",
         main=["python/uncertainty.py", "workinguncertaintyscript.txt"],
         folders=["contracts/Uncertainty Smart Contracts"]),
]

HERE = Path(__file__).resolve().parent
SKIP_DIRS = {"node_modules", ".git", ".next", "__pycache__"}


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def folder_stats(path: Path):
    n, size, newest = 0, 0, 0.0
    for p in path.rglob("*"):
        if any(part in SKIP_DIRS for part in p.parts):
            continue
        if p.is_file():
            st = p.stat()
            n += 1
            size += st.st_size
            newest = max(newest, st.st_mtime)
    return n, size, newest


def build_catalogue(root: Path):
    out = []
    for w in FEATURED:
        entry = dict(key=w["key"], title=w["title"], summary=w["summary"],
                     files=[], folders=[], newest=0.0)
        for rel in w["main"]:
            p = root / rel
            if p.is_file():
                st = p.stat()
                entry["files"].append(dict(path=rel, bytes=st.st_size, sha256=sha256(p)))
                entry["newest"] = max(entry["newest"], st.st_mtime)
            else:
                entry["files"].append(dict(path=rel, missing=True))
        for rel in w["folders"]:
            p = root / rel
            if p.is_dir():
                n, size, newest = folder_stats(p)
                entry["folders"].append(dict(path=rel, files=n, bytes=size))
                entry["newest"] = max(entry["newest"], newest)
            else:
                entry["folders"].append(dict(path=rel, missing=True))
        entry["year"] = (dt.datetime.fromtimestamp(entry["newest"]).year
                         if entry["newest"] else dt.date.today().year)
        entry["version"] = _version(entry)
        out.append(entry)
    return out


def _version(entry):
    """Short fingerprint over the hashes of the main files: changes when they change."""
    h = hashlib.sha256()
    for f in entry["files"]:
        h.update((f["path"] + f.get("sha256", "missing")).encode())
    return h.hexdigest()[:12]


def human(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024


def write_markdown(cat, path, generated):
    lines = [f"# Featured works - {CENTER}", "",
             f"{INSTITUTION}. Generated {generated} by `features/featured_works.py`.", ""]
    for e in cat:
        lines += [f"## {e['title']}", "", e["summary"], "",
                  f"Version fingerprint: `{e['version']}`  |  last changed: {e['year']}", "",
                  "| Main file | Size | SHA-256 |", "|---|---|---|"]
        for f in e["files"]:
            if f.get("missing"):
                lines.append(f"| `{f['path']}` | - | not found |")
            else:
                lines.append(f"| `{f['path']}` | {human(f['bytes'])} | `{f['sha256'][:16]}...` |")
        lines += ["", "| Folder | Files | Size |", "|---|---|---|"]
        for f in e["folders"]:
            if f.get("missing"):
                lines.append(f"| `{f['path']}/` | not found | - |")
            else:
                lines.append(f"| `{f['path']}/` | {f['files']} | {human(f['bytes'])} |")
        lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


def bib_escape(s):
    return re.sub(r"([&%$#_{}])", r"\\\1", s)


def write_bibtex(cat, path):
    blocks = []
    for e in cat:
        blocks.append(
            "@misc{%s_%d,\n"
            "  author       = {%s},\n"
            "  title        = {%s},\n"
            "  year         = {%d},\n"
            "  organization = {%s},\n"
            "  howpublished = {Source code and results, %s},\n"
            "  note         = {Version fingerprint %s. TODO: add repository URL or DOI}\n"
            "}\n" % (e["key"], e["year"], AUTHORS, bib_escape(e["title"]), e["year"],
                     bib_escape(CENTER), bib_escape(INSTITUTION), e["version"]))
    path.write_text("\n".join(blocks), encoding="utf-8")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--root", type=Path, default=HERE.parent,
                    help="project root (default: parent of the features folder)")
    ap.add_argument("--list", action="store_true", help="print only, write nothing")
    a = ap.parse_args()
    root = a.root.resolve()
    cat = build_catalogue(root)
    generated = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    if a.list:
        for e in cat:
            ok = sum(1 for f in e["files"] if not f.get("missing"))
            fo = sum(1 for f in e["folders"] if not f.get("missing"))
            print(f"{e['key']:<12} {e['title']:<34} files {ok}/{len(e['files'])}  "
                  f"folders {fo}/{len(e['folders'])}  v{e['version']}")
        return
    (HERE / "featured_works.json").write_text(
        json.dumps(dict(center=CENTER, generated=generated, root=str(root), works=cat),
                   indent=2), encoding="utf-8")
    write_markdown(cat, HERE / "FEATURED_WORKS.md", generated)
    write_bibtex(cat, HERE / "featured_works.bib")
    print(f"Wrote FEATURED_WORKS.md, featured_works.json, featured_works.bib in {HERE}")
    missing = [(e["key"], f["path"]) for e in cat for f in e["files"] + e["folders"]
               if f.get("missing")]
    if missing:
        print("Not found (edit FEATURED if these were renamed):")
        for k, p in missing:
            print(f"  {k}: {p}")


if __name__ == "__main__":
    main()
