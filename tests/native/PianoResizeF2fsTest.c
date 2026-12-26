#define main helper_main
#include "piano_resize_f2fs.c"
#undef main

int main(int argc, char **argv)
{
    uint64_t blocks = 0, section = 0;

    if (argc != 2)
        return 2;
    int fd = open(argv[1], O_RDONLY);
    if (fd < 0)
        return 1;
    int status = supers(fd, &blocks, &section);
    close(fd);
    return status || blocks != 100000 || section != 512;
}
