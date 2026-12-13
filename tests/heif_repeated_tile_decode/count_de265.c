#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdio.h>
#include <stdlib.h>
#include <stdatomic.h>

static atomic_int pictures;

/* libheif 1.10.0's libde265 plugin produces one picture per full HEVC decode
 * via de265_get_next_picture. Later libde265 still returns the picture through
 * this symbol. Counting non-NULL results measures full decodes, not a
 * particular libheif helper.
 */
const void *de265_get_next_picture(void *ctx)
{
  static const void *(*real_fn)(void *) = NULL;
  const void *img;

  if (!real_fn)
    real_fn = dlsym(RTLD_NEXT, "de265_get_next_picture");
  img = real_fn(ctx);
  if (img)
    atomic_fetch_add(&pictures, 1);
  return img;
}

__attribute__((destructor)) static void dump_count(void)
{
  const char *path = getenv("DE265_COUNT_FILE");
  FILE *f;

  if (!path)
    return;
  f = fopen(path, "w");
  if (!f)
    return;
  fprintf(f, "%d\n", atomic_load(&pictures));
  fclose(f);
}
