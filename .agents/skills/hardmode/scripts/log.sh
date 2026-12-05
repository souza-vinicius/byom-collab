#!/usr/bin/env bash
# Adiciona uma linha bem-formada ao log de decisões TSV do hardmode.
# Uso: log.sh <arquivo-log> <phase> <decision> <why> <evidence> <result>
set -euo pipefail

if [ "$#" -ne 6 ]; then
	printf 'uso: log.sh <arquivo-log> <phase> <decision> <why> <evidence> <result>\n' >&2
	exit 1
fi

logfile="$1"
shift

logdir="$(dirname "$logfile")"
if [ -n "$logdir" ] && [ "$logdir" != "." ] && [ ! -d "$logdir" ]; then
	mkdir -p "$logdir"
fi

# Usa sempre `>>` (nunca `>`): em mounts de rede instáveis, uma falha no teste
# de arquivo vazio gera no máximo um header duplicado, nunca perda do histórico.
if [ ! -s "$logfile" ]; then
	printf 'ts\tphase\tdecision\twhy\tevidence\tresult\n' >> "$logfile"
fi

ts="$(date -u +%Y-%m-%dT%H:%M:%SZ)"

# Remove tabs e quebras de linha para manter cada registro em uma linha, e
# prefixa com apóstrofo células iniciadas por =, +, - ou @ (anti formula injection).
clean() {
	local v
	v=$(printf '%s' "$1" | tr '\t\n\r' '   ')
	case "$v" in
		=*|+*|-*|@*) printf "'%s" "$v" ;;
		*) printf '%s' "$v" ;;
	esac
}

printf '%s\t%s\t%s\t%s\t%s\t%s\n' \
	"$ts" "$(clean "$1")" "$(clean "$2")" "$(clean "$3")" "$(clean "$4")" "$(clean "$5")" \
	>> "$logfile"
