# source this: puts the local rea, Node.js and Rizin on PATH
T=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
export PATH="$T/rea/node_modules/.bin:$T/node-v24.22.3-linux-x64/bin:$T/rizin-v0.9.1/bin:$PATH"
export REA_RIZIN_COMMAND="$T/rizin-v0.9.1/bin/rizin"
export npm_config_cache="$T/npm-cache"
