source "$1/PKGBUILD"
for index in "${!source[@]}"; do
    printf "%s\t%s\n" "${source[index]}" "${sha256sums[index]}"
done
