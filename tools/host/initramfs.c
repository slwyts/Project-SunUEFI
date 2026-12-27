// SPDX-License-Identifier: BSD-2-Clause-Patent
// Stream an mtree manifest and its payloads into a reproducible newc archive.
#define _POSIX_C_SOURCE 200809L
#include <archive.h>
#include <archive_entry.h>
#include <err.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

static void check(struct archive *archive, int status)
{
    if (status != ARCHIVE_OK)
        errx(1, "%s", archive_error_string(archive));
}

int main(void)
{
    struct archive *input = archive_read_new();
    struct archive *output = archive_write_new();
    struct archive_entry *entry;
    unsigned char buffer[65536];
    int64_t inode = 0;
    int status;

    if (!input || !output)
        errx(1, "cannot allocate initramfs archive");
    check(input, archive_read_support_format_mtree(input));
    check(input, archive_read_set_format_option(input, "mtree", "checkfs", "1"));
    check(input, archive_read_open_fd(input, STDIN_FILENO, sizeof(buffer)));
    check(output, archive_write_set_format_cpio_newc(output));
    check(output, archive_write_set_bytes_per_block(output, sizeof(buffer)));
    check(output, archive_write_set_bytes_in_last_block(output, 512));
    check(output, archive_write_open_fd(output, STDOUT_FILENO));

    while ((status = archive_read_next_header(input, &entry)) != ARCHIVE_EOF) {
        check(input, status);
        const char *path = archive_entry_pathname(entry);
        if (strncmp(path, "./", 2) != 0)
            errx(1, "expected a full mtree path: %s", path);
        char *name = strdup(path + 2);
        if (!name)
            err(1, "strdup");
        archive_entry_copy_pathname(entry, name);
        free(name);
        // mtree imports the source filesystem's inode and device for content=.
        archive_entry_set_dev(entry, 0);
        archive_entry_set_ino64(entry, ++inode);
        archive_entry_set_nlink(entry, archive_entry_filetype(entry) == AE_IFDIR ? 2 : 1);
        int64_t size = archive_entry_size(entry);
        if (size < 0 || size > UINT32_MAX)
            errx(1, "file too large for newc: %s", archive_entry_pathname(entry));
        check(output, archive_write_header(output, entry));
        int64_t copied = 0;
        ssize_t bytes;
        while ((bytes = archive_read_data(input, buffer, sizeof(buffer))) > 0) {
            if (archive_write_data(output, buffer, bytes) != bytes)
                errx(1, "cannot write %s", archive_entry_pathname(entry));
            copied += bytes;
        }
        if (bytes < 0 || copied != size)
            errx(1, "incomplete read of %s", archive_entry_pathname(entry));
        check(output, archive_write_finish_entry(output));
    }
    check(input, archive_read_close(input));
    check(output, archive_write_close(output));
    archive_read_free(input);
    archive_write_free(output);
    return 0;
}
