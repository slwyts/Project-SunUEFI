#define _GNU_SOURCE
#include <fcntl.h>
#include <signal.h>
#include <stdlib.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <unistd.h>

int main(void)
{
    int ready[2];
    char value;
    if (pipe(ready))
        return 1;
    pid_t child = fork();
    if (child < 0)
        return 2;
    if (!child) {
        close(ready[0]);
        if (setsid() < 0 || chroot("/dev") || chdir("/"))
            _exit(3);
        int fd = open("/retained", O_CREAT | O_WRONLY, 0600);
        if (fd < 0)
            _exit(4);
        signal(SIGTERM, SIG_IGN);
        if (write(ready[1], "1", 1) != 1)
            _exit(5);
        close(ready[1]);
        for (;;)
            pause();
    }
    close(ready[1]);
    return read(ready[0], &value, 1) == 1 ? 0 : 6;
}
