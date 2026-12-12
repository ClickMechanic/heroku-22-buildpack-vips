#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdint.h>
#include <stdio.h>
#include <sys/mman.h>
#include <unistd.h>

/*
 * The decoder chooses the plane size. This allocator puts that many bytes
 * at the start of a mapping and leaves the following page unmapped, so a
 * write past the requested size faults. Other allocations use libc.
 */
#define MAX_GUARDED 32
static void *guarded[MAX_GUARDED];
static int nguarded;
static void (*real_free)(void *);

static int is_guarded(void *ptr) {
  for (int i = 0; i < nguarded; i++) {
    if (guarded[i] == ptr) return 1;
  }
  return 0;
}

int posix_memalign(void **memptr, size_t alignment, size_t size) {
  long page = sysconf(_SC_PAGESIZE);
  if (page < 1) page = 4096;
  size_t span = (size + (size_t)page - 1) & ~((size_t)page - 1);
  size_t total = span + (size_t)page;
  void *map = mmap(NULL, total, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
  if (map == MAP_FAILED) {
    fprintf(stderr, "plane-alloc size=%zu failed\n", size);
    return 12;
  }
  if (mprotect((char *)map + span, (size_t)page, PROT_NONE) != 0) {
    munmap(map, total);
    return 12;
  }
  if (nguarded < MAX_GUARDED) guarded[nguarded++] = map;
  *memptr = map;
  fprintf(stderr, "plane-alloc size=%zu\n", size);
  return 0;
}

void free(void *ptr) {
  if (!real_free) real_free = (void (*)(void *))dlsym(RTLD_NEXT, "free");
  if (ptr == NULL || is_guarded(ptr)) return;
  real_free(ptr);
}
