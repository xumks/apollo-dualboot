/* SPDX-License-Identifier: MIT
 * Host-only libfdt harness. Reads/writes regular local files, never devices.
 */
#include <stdio.h>
#include <stdlib.h>
#include <sys/stat.h>
#include "libfdt.h"

static void *read_regular(const char *path, size_t *length) {
    struct stat st;
    if (stat(path, &st) || !S_ISREG(st.st_mode) || st.st_size <= 0 || st.st_size > 16*1024*1024)
        return NULL;
    FILE *stream=fopen(path,"rb");
    if (!stream) return NULL;
    *length=(size_t)st.st_size;
    void *data=malloc(*length);
    if (!data || fread(data,1,*length,stream)!=*length) { free(data); fclose(stream); return NULL; }
    fclose(stream);
    return data;
}

int main(int argc,char **argv) {
    if (argc!=4) return 64;
    size_t base_len,overlay_len;
    void *base=read_regular(argv[1],&base_len),*overlay=read_regular(argv[2],&overlay_len);
    if (!base || !overlay || fdt_check_header(base) || fdt_check_header(overlay) ||
        fdt_totalsize(base)>base_len || fdt_totalsize(overlay)>overlay_len) return 65;
    int capacity=16*1024*1024;
    void *output=malloc((size_t)capacity);
    if (!output) return 66;
    int status=fdt_open_into(base,output,capacity);
    if (!status) status=fdt_overlay_apply(output,overlay);
    if (!status) status=fdt_pack(output);
    if (status) { fprintf(stderr,"libfdt: %s\n",fdt_strerror(status)); return 67; }
    FILE *stream=fopen(argv[3],"wb");
    if (!stream) return 68;
    size_t size=fdt_totalsize(output);
    if (fwrite(output,1,size,stream)!=size || fclose(stream)) return 69;
    free(base); free(overlay); free(output);
    return 0;
}
