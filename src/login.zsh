# Sourced by the managed block in .zprofile. Return before changing any variables
# if Homebrew, this profile or the inputs might need a fresh shellenv.
[[ ${SHELL-} = /bin/zsh && ! -o xtrace &&
   ${PATH-}: != /opt/homebrew/bin:/opt/homebrew/sbin:* &&
   -x /opt/homebrew/bin/brew && ! -L /opt/homebrew/bin/brew && ! -L /usr/local/bin/brew &&
   -z ${HOMEBREW_SHELL_NAME-} && -z ${HOMEBREW_PATH-} && -z ${HOMEBREW_BREW_FILE-} &&
   -z ${HOMEBREW_XDG_CONFIG_HOME-} &&
   ! -e /etc/homebrew/brew.env && ! -e /opt/homebrew/etc/homebrew/brew.env &&
   ! -e ${XDG_CONFIG_HOME:-$HOME/.config}/homebrew/brew.env && ! -e $HOME/.homebrew/brew.env &&
   -f ${ZDOTDIR:-$HOME}/.zprofile && -f ${ZDOTDIR:-$HOME}/.swarmanything/profile.json &&
   -f /opt/homebrew/Library/Homebrew/brew.sh &&
   -f /opt/homebrew/Library/Homebrew/cmd/shellenv.sh && -f /opt/homebrew/.git/HEAD &&
   /opt/homebrew/bin/brew -ot ${ZDOTDIR:-$HOME}/.swarmanything/profile.json &&
   /opt/homebrew/Library/Homebrew/brew.sh -ot ${ZDOTDIR:-$HOME}/.swarmanything/profile.json &&
   /opt/homebrew/Library/Homebrew/cmd/shellenv.sh -ot ${ZDOTDIR:-$HOME}/.swarmanything/profile.json &&
   /opt/homebrew/.git/HEAD -ot ${ZDOTDIR:-$HOME}/.swarmanything/profile.json &&
   ! ${ZDOTDIR:-$HOME}/.zprofile -nt ${ZDOTDIR:-$HOME}/.swarmanything/profile.json ]] || return 1

export HOMEBREW_PREFIX=/opt/homebrew HOMEBREW_CELLAR=/opt/homebrew/Cellar HOMEBREW_REPOSITORY=/opt/homebrew
fpath[1,0]=/opt/homebrew/share/zsh/site-functions
export FPATH
export PATH="/opt/homebrew/bin:/opt/homebrew/sbin${PATH+:$PATH}"
if [[ -n ${MANPATH-} ]]; then
  MANPATH=${MANPATH%"${MANPATH##*[!:]}"}
  export MANPATH=":${MANPATH#"${MANPATH%%[!:]*}"}"
fi
export INFOPATH="/opt/homebrew/share/info:${INFOPATH:-}"
