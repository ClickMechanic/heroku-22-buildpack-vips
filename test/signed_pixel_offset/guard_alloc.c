#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <pthread.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>

/*
 * Wraps the plane allocator used by the vendored libde265.
 *
 * The decoder asks posix_memalign for a plane, then reads and writes pixels
 * through that pointer. This wrapper maps a large inaccessible region and
 * enables only the requested size, plus one page on each side for the SIMD
 * overread the library already reserves. An access outside that window is
 * reported as OUT_OF_BOUNDS and the process exits 42.
 *
 * Requests above 256MB are refused. A corrected wide size calculation for a
 * frame this large asks for more than that and must fail the decode, rather
 * than commit a multi-gigabyte plane. The overflow under test asks for a
 * wrapped size well below the cap and then touches memory outside it.
 */

struct block {
  void *user;
  void *map;
  size_t span;
};

static struct block blocks[128];
static pthread_mutex_t mu = PTHREAD_MUTEX_INITIALIZER;

static void onsegv(int sig, siginfo_t *info, void *u) {
  (void)sig;
  (void)u;
  fprintf(stderr, "OUT_OF_BOUNDS access at %p\n", info ? info->si_addr : NULL);
  _exit(42);
}

__attribute__((constructor)) static void init(void) {
  struct sigaction sa;
  memset(&sa, 0, sizeof(sa));
  sa.sa_sigaction = onsegv;
  sa.sa_flags = SA_SIGINFO;
  sigaction(SIGSEGV, &sa, NULL);
  sigaction(SIGBUS, &sa, NULL);
}

static void remember(void *user, void *map, size_t span) {
  pthread_mutex_lock(&mu);
  for (int i = 0; i < 128; i++) {
    if (!blocks[i].user) {
      blocks[i].user = user;
      blocks[i].map = map;
      blocks[i].span = span;
      pthread_mutex_unlock(&mu);
      return;
    }
  }
  pthread_mutex_unlock(&mu);
  fprintf(stderr, "block table full\n");
  _exit(2);
}

int posix_memalign(void **memptr, size_t alignment, size_t size) {
  fprintf(stderr, "posix_memalign align=%zu size=%zu\n", alignment, size);
  if (size > 256ul * 1024ul * 1024ul || alignment == 0 || alignment > 4096) {
    fprintf(stderr, "refused allocation of %zu bytes\n", size);
    return ENOMEM;
  }

  long pagesz = sysconf(_SC_PAGESIZE);
  size_t span = (size_t)4 << 30;
  void *map = mmap(NULL, span, PROT_NONE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
  if (map == MAP_FAILED) {
    return ENOMEM;
  }

  size_t slack = (size_t)pagesz;
  size_t tail = (size_t)pagesz;
  size_t writable = slack + size + tail;
  writable = (writable + (size_t)pagesz - 1) & ~((size_t)pagesz - 1);
  size_t off = (span / 2) & ~((size_t)pagesz - 1);
  if (mprotect((char *)map + off, writable, PROT_READ | PROT_WRITE) != 0) {
    munmap(map, span);
    return ENOMEM;
  }

  *memptr = (char *)map + off + slack;
  remember(*memptr, map, span);
  return 0;
}

void free(void *ptr) {
  static void (*real_free)(void *) = NULL;
  if (!real_free) {
    real_free = (void (*)(void *))dlsym(RTLD_NEXT, "free");
  }
  if (!ptr) {
    real_free(ptr);
    return;
  }

  pthread_mutex_lock(&mu);
  for (int i = 0; i < 128; i++) {
    if (blocks[i].user == ptr) {
      void *map = blocks[i].map;
      size_t span = blocks[i].span;
      blocks[i].user = NULL;
      pthread_mutex_unlock(&mu);
      munmap(map, span);
      return;
    }
  }
  pthread_mutex_unlock(&mu);
  real_free(ptr);
}
