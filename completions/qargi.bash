# bash completion for qargi: `install.sh --user` installs it, or source this file. The candidates come from `qargi __complete`.
_qargi() {
  local cur prefix='' out
  local -a words
  COMPREPLY=()
  cur=${COMP_WORDS[COMP_CWORD]}
  words=("${COMP_WORDS[@]:1:COMP_CWORD}")
  # --option=value: bash splits the word at '='
  if [[ $cur == = && $COMP_CWORD -ge 2 ]]; then
    prefix=${COMP_WORDS[COMP_CWORD-1]}=; cur=''
    words=("${COMP_WORDS[@]:1:COMP_CWORD-2}" "$prefix")
  elif [[ $COMP_CWORD -ge 3 && ${COMP_WORDS[COMP_CWORD-1]} == = ]]; then
    prefix=${COMP_WORDS[COMP_CWORD-2]}=
    words=("${COMP_WORDS[@]:1:COMP_CWORD-3}" "$prefix$cur")
  fi
  out=$(qargi __complete "${words[@]}" 2>/dev/null) || return 0
  case $out in
    @file*) compopt -o filenames 2>/dev/null; mapfile -t COMPREPLY < <(compgen -f -- "$cur"); return 0;;
    @dir*)  compopt -o filenames 2>/dev/null; mapfile -t COMPREPLY < <(compgen -d -- "$cur"); return 0;;
  esac
  mapfile -t COMPREPLY < <(compgen -W "$out" -- "$prefix$cur")
  [[ -z $prefix ]] || COMPREPLY=("${COMPREPLY[@]#"$prefix"}")
}
complete -F _qargi qargi
