set -eu
cat /etc/os-release
dpkg --print-architecture
getconf LONG_BIT
getconf GNU_LIBC_VERSION
bash --version | head -n 1
printf piano-arm64 | sha256sum
/bin/bash -c 'printf "%s\n" child-exec-ok'
