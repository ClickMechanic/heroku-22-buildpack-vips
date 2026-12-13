/* Count de265_decode calls made by the vendored libheif/libde265.
 * The real decoder still runs; this only observes it.
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdio.h>

typedef int (*decode_fn)(void *ctx, int *more);

static int decode_calls;

int de265_decode(void *ctx, int *more)
{
  decode_calls++;
  decode_fn real = (decode_fn) dlsym(RTLD_NEXT, "de265_decode");
  return real(ctx, more);
}

__attribute__((destructor)) static void report(void)
{
  fprintf(stderr, "COUNTS decode=%d\n", decode_calls);
}
