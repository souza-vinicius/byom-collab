#!/usr/bin/env bash
# Auditoria somente leitura de git worktrees (agnóstica de IDE/agente).
# Classifica cada worktree por tamanho, idade, estado de merge, WIP não commitado,
# estado remoto e PR no GitHub (quando `gh` e `jq` estão disponíveis).
# Nunca deleta nada; a remoção é sempre decisão explícita do operador.
#
# Uso: worktree-audit.sh [-b|--base <ref>] [caminho-do-repo]
#   caminho-do-repo: padrão é o repositório git atual.
#   -b, --base: ref base para checar MERGED (padrão: origin/HEAD, origin/main, origin/master).
set -u

base=""
while [ $# -gt 0 ]; do
	case "$1" in
	-b|--base) [ $# -ge 2 ] || { echo "erro: $1 exige uma ref" >&2; exit 2; }; base="$2"; shift 2 ;;
	-h|--help) sed -n '2,/^set -u/p' "$0" | sed '$d; s/^# \{0,1\}//'; exit 0 ;;
	-*) echo "erro: opção desconhecida: $1" >&2; exit 2 ;;
	*) break ;;
	esac
done

repo="${1:-$(git rev-parse --show-toplevel 2>/dev/null)}"
[ -z "$repo" ] && { echo "erro: fora de um repositório git; informe o caminho" >&2; exit 1; }
cd "$repo" || exit 1
git rev-parse --git-dir >/dev/null 2>&1 || { echo "erro: não é um repositório git: $repo" >&2; exit 1; }

main_wt=$(git worktree list --porcelain | awk '/^worktree /{sub(/^worktree /, ""); print; exit}')

if [ -z "$base" ]; then
	for cand in "$(git symbolic-ref --short refs/remotes/origin/HEAD 2>/dev/null)" origin/main origin/master; do
		[ -n "$cand" ] && git rev-parse --verify --quiet "$cand^{commit}" >/dev/null && { base="$cand"; break; }
	done
	[ -z "$base" ] && { echo "erro: nenhuma ref base encontrada (origin/HEAD, origin/main, origin/master); use -b <ref>" >&2; exit 1; }
	echo "aviso: -b não informado; MERGED será comparado contra $base" >&2
fi

case "$base" in
origin/*) git fetch origin "+refs/heads/${base#origin/}:refs/remotes/$base" --quiet 2>/dev/null \
	|| echo "aviso: falha ao atualizar $base; coluna MERGED pode estar desatualizada" >&2 ;;
esac
git rev-parse --verify --quiet "$base^{commit}" >/dev/null 2>&1 || { echo "erro: ref base não encontrada: $base" >&2; exit 1; }

# Consulta PRs via gh + jq apenas quando ambos existem; alerta explicitamente se ausentes.
prs=$(mktemp)
trap 'rm -f "$prs"' EXIT
pr_lookup="off"
if command -v gh >/dev/null 2>&1 && command -v jq >/dev/null 2>&1; then
	if raw=$(gh pr list --author "@me" --state all --limit 1000 --json number,state,headRefName 2>/dev/null); then
		printf '%s' "$raw" | jq '[.[] | {number, state: (.state | ascii_downcase), head: .headRefName}]' > "$prs" 2>/dev/null
		pr_lookup="on"
	else
		echo "aviso: 'gh pr list' falhou; coluna PR ficará indisponível (bucket 'safe' será conservador)" >&2
	fi
else
	echo "aviso: 'gh' ou 'jq' ausente no PATH; coluna PR não será consultada" >&2
fi
[ -s "$prs" ] || echo "[]" > "$prs"

now=$(date +%s)

echo "# base: $base | pr_lookup: $pr_lookup"
printf "SIZE\tAGE\tMERGED\tDIRTY\tREMOTE\tPR\tBUCKET\tWORKTREE\n"

git worktree list --porcelain | awk '/^worktree /{sub(/^worktree /, ""); print}' | while read -r wt; do
	[ "$wt" = "$main_wt" ] && continue

	size=$(du -sh "$wt" 2>/dev/null | awk '{print $1}')
	head=$(git -C "$wt" rev-parse HEAD 2>/dev/null)
	head_ts=$(git -C "$wt" log -1 --format='%ct' HEAD 2>/dev/null || echo 0)
	age=$([ "$head_ts" -gt 0 ] 2>/dev/null && echo "$(( (now - head_ts) / 86400 ))d" || echo "?")

	git merge-base --is-ancestor "$head" "$base" 2>/dev/null && merged=YES || merged=no

	porcelain=$(git -C "$wt" status --porcelain 2>/dev/null)
	if [ -z "$porcelain" ]; then dirty=clean
	elif printf '%s\n' "$porcelain" | grep -qv '^??'; then
		dirty="wip:$(printf '%s\n' "$porcelain" | grep -cv '^??')"
	else dirty="scratch:$(printf '%s\n' "$porcelain" | grep -c '^??')"; fi

	branch=$(git -C "$wt" symbolic-ref --quiet --short HEAD 2>/dev/null || echo "")
	if [ -z "$branch" ]; then remote=detached
	elif git -C "$wt" show-ref --verify --quiet "refs/remotes/origin/$branch"; then
		[ "$(git -C "$wt" rev-parse "origin/$branch" 2>/dev/null)" = "$head" ] \
			&& remote=pushed \
			|| remote="ahead$(git -C "$wt" rev-list --count "origin/$branch..HEAD" 2>/dev/null)"
	else remote=no-remote; fi

	pr="-"
	if [ "$pr_lookup" = "on" ] && [ -n "$branch" ]; then
		found=$(jq -r --arg b "$branch" '.[] | select(.head==$b) | "#\(.number)/\(.state)"' "$prs" 2>/dev/null | head -1)
		[ -n "$found" ] && pr="$found"
	fi

	case "$dirty" in wip:*) bucket=hold-wip ;; *)
		case "$pr" in */open|*/draft) bucket=hold-open-pr ;; *)
			if [ "$merged" = YES ] || [ "$pr" != "-" ]; then bucket=safe
			else bucket=review; fi ;;
		esac ;;
	esac

	printf "%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n" \
		"$size" "$age" "$merged" "$dirty" "$remote" "$pr" "$bucket" "$wt"
done | sort -t$'\t' -k1,1 -rh
