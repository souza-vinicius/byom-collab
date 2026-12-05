#!/usr/bin/env bash
# Validador determinístico da skill hardmode.
# Verifica: paridade 1:1 de princípios/playbooks/workflows, links relativos e locais,
# zero workflows órfãos, zero __pycache__/.pyc, zero vazamentos em .md/.py/.sh,
# permissões de scripts e suíte unitária do watch_pr.
set -euo pipefail

skill_dir="$(cd "$(dirname "$0")/.." && pwd)"

python3 -B - "$skill_dir" << 'PYEOF'
import glob, os, re, subprocess, sys

base = sys.argv[1]
errors = []

skill_path = os.path.join(base, "SKILL.md")
if not os.path.isfile(skill_path):
    sys.exit(f"ERRO: SKILL.md não encontrado em {base}")

with open(skill_path, encoding="utf-8") as f:
    skill_md = f.read()

# 1. Paridade 1:1 de principles/
pr_refs = set(re.findall(r"principles/([a-z0-9-]+\.md)", skill_md))
pr_exist = {os.path.basename(p) for p in glob.glob(os.path.join(base, "principles", "*.md"))}
if pr_refs != pr_exist:
    errors.append(f"Divergência em principles/: faltando={sorted(pr_refs - pr_exist)}, órfãos={sorted(pr_exist - pr_refs)}")

# 2. Paridade 1:1 de playbooks/
pb_section = skill_md.split("## Playbooks", 1)[1].split("## Workflows Sob Demanda", 1)[0] if "## Playbooks" in skill_md else ""
pb_refs = set(re.findall(r"`([a-z0-9-]+)`", pb_section)) - {"playbooks/<nome>.md"}
pb_exist = {os.path.basename(p)[:-3] for p in glob.glob(os.path.join(base, "playbooks", "*.md"))}
if pb_refs != pb_exist:
    errors.append(f"Divergência em playbooks/: faltando={sorted(pb_refs - pb_exist)}, órfãos={sorted(pb_exist - pb_refs)}")

# 3. Workflows citados no SKILL.md existem e nenhum workflow/reference é órfão
wf_refs = set(re.findall(r"workflows/([a-z0-9-]+\.md)", skill_md))
wf_section = skill_md.split("## Workflows Sob Demanda", 1)[1] if "## Workflows Sob Demanda" in skill_md else ""
wf_table_refs = {f"{x}.md" for x in re.findall(r"`([a-z0-9-]+)`", wf_section)}
wf_exist = {os.path.basename(p) for p in glob.glob(os.path.join(base, "workflows", "*.md"))}
if (wf_refs | wf_table_refs) - wf_exist:
    errors.append(f"Workflows ausentes citados no SKILL.md: {sorted((wf_refs | wf_table_refs) - wf_exist)}")

all_md = sorted(glob.glob(os.path.join(base, "**", "*.md"), recursive=True))
non_readme_md = [p for p in all_md if os.path.basename(p) != "README.md"]
for wf in sorted(wf_exist):
    stem = wf[:-3]
    referenced = False
    for p in non_readme_md:
        if os.path.abspath(p) == os.path.abspath(os.path.join(base, "workflows", wf)):
            continue
        with open(p, encoding="utf-8") as f:
            txt = f.read()
        if wf in txt or (os.path.abspath(p) == os.path.abspath(skill_path) and f"`{stem}`" in txt):
            referenced = True
            break
    if not referenced:
        errors.append(f"Workflow órfão (não citado por SKILL.md, playbooks ou outros workflows): workflows/{wf}")

ref_exist = {os.path.basename(p) for p in glob.glob(os.path.join(base, "references", "*.md"))}
for rf in sorted(ref_exist):
    referenced = False
    for p in non_readme_md:
        if os.path.abspath(p) == os.path.abspath(os.path.join(base, "references", rf)):
            continue
        with open(p, encoding="utf-8") as f:
            if rf in f.read():
                referenced = True
                break
    if not referenced:
        errors.append(f"Referência órfã (não citada em nenhum arquivo): references/{rf}")

# 4. Integridade de links relativos e referências locais em backticks
for p in all_md:
    d = os.path.dirname(p)
    rel_p = os.path.relpath(p, base)
    with open(p, encoding="utf-8") as f:
        txt = f.read()
    for m in re.finditer(r"(\.\./(?:principles|workflows|playbooks|scripts|references)/[a-z0-9_.-]+)", txt):
        target = os.path.normpath(os.path.join(d, m.group(1)))
        if not os.path.exists(target):
            errors.append(f"Link relativo quebrado em {rel_p}: {m.group(1)}")
    for m in re.finditer(r"`((?:\.\./)?(?:principles/|workflows/|playbooks/|scripts/|references/)?[a-z0-9_-]+\.(?:md|sh))`", txt):
        ref = m.group(1)
        if ref in ("SKILL.md", "worker.md", "README.md"):
            continue
        if ref.startswith(("principles/", "workflows/", "playbooks/", "scripts/", "references/")):
            target = os.path.join(base, ref)
        elif ref.startswith("../"):
            target = os.path.normpath(os.path.join(d, ref))
        else:
            target = os.path.join(d, ref)
        if not os.path.exists(target):
            errors.append(f"Referência local quebrada em {rel_p}: `{ref}`")

# 5. Zero __pycache__ ou .pyc dentro da pasta da skill
for root, dirs, files in os.walk(base):
    if "__pycache__" in dirs:
        errors.append(f"Diretório __pycache__ encontrado: {os.path.relpath(os.path.join(root, '__pycache__'), base)}")
    for fname in files:
        if fname.endswith(".pyc"):
            errors.append(f"Arquivo .pyc encontrado: {os.path.relpath(os.path.join(root, fname), base)}")

# 6. Zero vazamentos de termos proprietários em .md, .py e .sh
bad_terms = [
    "poteto", "comment-sicko", "pstack-models", "cursor-team-kit",
    "disable-model-invocation", "Origin CLI", "Bugbot", "unslop",
    "show-me-your-work", "AskQuestion", "generalPurpose", "/loop"
]
scan_files = (
    non_readme_md
    + sorted(glob.glob(os.path.join(base, "scripts", "**", "*.py"), recursive=True))
    + sorted(glob.glob(os.path.join(base, "scripts", "**", "*.sh"), recursive=True))
)
self_script = os.path.abspath(os.path.join(base, "scripts", "validate-hardmode.sh"))
for p in scan_files:
    if os.path.abspath(p) == self_script:
        continue
    with open(p, encoding="utf-8") as f:
        txt = f.read()
    for term in bad_terms:
        if term.lower() in txt.lower():
            errors.append(f"Vazamento proprietário em {os.path.relpath(p, base)}: '{term}'")

# 7. Scripts executáveis (scripts/*.sh e scripts/watch-pr)
executables = sorted(glob.glob(os.path.join(base, "scripts", "*.sh")))
watch_pr_bin = os.path.join(base, "scripts", "watch-pr")
if os.path.isfile(watch_pr_bin):
    executables.append(watch_pr_bin)
else:
    errors.append("Binário ausente: scripts/watch-pr")
for sh in executables:
    if not os.access(sh, os.X_OK):
        errors.append(f"Script sem permissão de execução (+x): {os.path.relpath(sh, base)}")

# 8. Suíte unitária do watch_pr (sem gerar .pyc)
tests_dir = os.path.join(base, "scripts", "watch_pr", "tests")
if os.path.isdir(tests_dir):
    res = subprocess.run(
        [sys.executable, "-B", "-m", "unittest", "discover", "-s", tests_dir],
        capture_output=True,
        text=True,
        check=False,
    )
    if res.returncode != 0:
        errors.append(f"Falha nos testes do watch_pr:\n{res.stdout}\n{res.stderr}".strip())
else:
    errors.append("Diretório de testes ausente: scripts/watch_pr/tests")

if errors:
    print("FALHA na validação do hardmode:", file=sys.stderr)
    for e in errors:
        print(f"  - {e}", file=sys.stderr)
    sys.exit(1)

print(f"OK: hardmode válido ({len(all_md)} docs, {len(pr_exist)} principles, {len(wf_exist)} workflows, {len(pb_exist)} playbooks, {len(ref_exist)} references, 0 órfãos, 0 __pycache__, 0 links quebrados, 0 vazamentos).")
PYEOF
