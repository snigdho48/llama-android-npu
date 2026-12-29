#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>

typedef void *ggml_backend_buffer_t;
typedef void (*clear_fn_t)(ggml_backend_buffer_t, uint8_t);
typedef bool (*is_host_fn_t)(ggml_backend_buffer_t);
typedef void *(*get_base_fn_t)(ggml_backend_buffer_t);
typedef size_t (*get_size_fn_t)(ggml_backend_buffer_t);

/* Strip ARM64 TBI top-byte tag (e.g. Android Scudo 0xb4...) for /proc/self/maps lookup. */
static inline uintptr_t untag(uintptr_t p) {
    return p & 0x00ffffffffffffffULL;
}

static int is_private_anon_vma(uintptr_t start, uintptr_t end) {
    uintptr_t ustart = untag(start);
    uintptr_t uend = untag(end);
    FILE *f = fopen("/proc/self/maps", "r");
    if (!f) return 0;
    char line[512];
    int ok = 0;
    while (fgets(line, sizeof(line), f)) {
        unsigned long long lo = 0, hi = 0;
        char perms[8] = {0};
        unsigned long long off = 0;
        unsigned int dev_maj = 0, dev_min = 0;
        unsigned long long inode = 0;
        int n = sscanf(line, "%llx-%llx %7s %llx %x:%x %llu",
                       &lo, &hi, perms, &off, &dev_maj, &dev_min, &inode);
        if (n < 7) continue;
        if (ustart >= (uintptr_t)lo && uend <= (uintptr_t)hi) {
            if (perms[0] == 'r' && perms[1] == 'w' && perms[3] == 'p' && inode == 0 && !strchr(line, '/')) {
                ok = 1;
            }
            break;
        }
    }
    fclose(f);
    return ok;
}

void ggml_backend_buffer_clear(ggml_backend_buffer_t buffer, uint8_t value) {
    static clear_fn_t real_clear = NULL;
    static is_host_fn_t fn_is_host = NULL;
    static get_base_fn_t fn_get_base = NULL;
    static get_size_fn_t fn_get_size = NULL;

    if (!real_clear) {
        real_clear = (clear_fn_t)dlsym(RTLD_NEXT, "ggml_backend_buffer_clear");
        fn_is_host = (is_host_fn_t)dlsym(RTLD_NEXT, "ggml_backend_buffer_is_host");
        fn_get_base = (get_base_fn_t)dlsym(RTLD_NEXT, "ggml_backend_buffer_get_base");
        fn_get_size = (get_size_fn_t)dlsym(RTLD_NEXT, "ggml_backend_buffer_get_size");
    }

    if (value == 0 && buffer && fn_is_host && fn_get_base && fn_get_size && fn_is_host(buffer)) {
        size_t sz = fn_get_size(buffer);
        void *base = fn_get_base(buffer);
        if (base && sz >= (64ULL * 1024ULL * 1024ULL)) {
            uintptr_t p0 = (uintptr_t)base;
            uintptr_t p1 = p0 + sz;
            if (is_private_anon_vma(p0, p1)) {
                size_t ps = (size_t)sysconf(_SC_PAGESIZE);
                uintptr_t a0 = (p0 + ps - 1) & ~(ps - 1);
                uintptr_t a1 = p1 & ~(ps - 1);
                if (a1 > a0 && madvise((void *)a0, (size_t)(a1 - a0), MADV_DONTNEED) == 0) {
                    if (a0 > p0) memset((void *)p0, 0, (size_t)(a0 - p0));
                    if (p1 > a1) memset((void *)a1, 0, (size_t)(p1 - a1));
                    return;
                }
            }
        }
    }
    if (real_clear) real_clear(buffer, value);
}
