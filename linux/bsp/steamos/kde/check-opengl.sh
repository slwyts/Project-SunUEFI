for module in opengl glx; do
    directory=$(pkg-config --variable=libdir "$module")
    case "$module" in opengl) library=libOpenGL.so ;; glx) library=libGLX.so ;; esac
    test -r "$directory/$library"
done
