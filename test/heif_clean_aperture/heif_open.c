/*
 * Opens a HEIF with the libheif this buildpack ships and, when the file
 * parses, decodes the primary image. libvips does the same two calls when an
 * app loads a HEIF (heif_context_read_from_reader, then heif_decode_image).
 *
 * Exit 0 means those calls returned. A floating-point exception exits 111.
 * Pass "require-decode" to also require a successful decode.
 */
#include <libheif/heif.h>

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <signal.h>
#include <unistd.h>

static void on_fpe(int sig)
{
  const char msg[] = "SIGFPE\n";
  (void) sig;
  if (write(STDERR_FILENO, msg, sizeof msg - 1)) {
  }
  _exit(111);
}

int main(int argc, char **argv)
{
  FILE *f;
  long n;
  unsigned char *buf;
  struct heif_context *ctx;
  struct heif_error err;
  struct heif_image_handle *handle = NULL;
  struct heif_image *img = NULL;
  int require_decode;

  if (argc < 2) {
    fprintf(stderr, "usage: %s <file.heic> [require-decode]\n", argv[0]);
    return 2;
  }
  require_decode = argc > 2 && strcmp(argv[2], "require-decode") == 0;

  signal(SIGFPE, on_fpe);

  f = fopen(argv[1], "rb");
  if (!f) {
    perror("fopen");
    return 2;
  }
  if (fseek(f, 0, SEEK_END) != 0) {
    perror("fseek");
    return 2;
  }
  n = ftell(f);
  if (n < 0) {
    perror("ftell");
    return 2;
  }
  if (fseek(f, 0, SEEK_SET) != 0) {
    perror("fseek");
    return 2;
  }
  buf = malloc((size_t) n);
  if (!buf) {
    fprintf(stderr, "out of memory\n");
    return 2;
  }
  if (fread(buf, 1, (size_t) n, f) != (size_t) n) {
    perror("fread");
    return 2;
  }
  fclose(f);

  ctx = heif_context_alloc();
  err = heif_context_read_from_memory(ctx, buf, (size_t) n, NULL);
  printf("read code=%d sub=%d\n", err.code, err.subcode);
  if (err.code == heif_error_Ok) {
    err = heif_context_get_primary_image_handle(ctx, &handle);
    printf("primary code=%d sub=%d\n", err.code, err.subcode);
    if (err.code == heif_error_Ok) {
      err = heif_decode_image(handle, &img, heif_colorspace_undefined,
                              heif_chroma_undefined, NULL);
      printf("decode code=%d sub=%d\n", err.code, err.subcode);
    }
  }

  if (require_decode && (err.code != heif_error_Ok || !img)) {
    fprintf(stderr, "expected a successful decode\n");
    if (img) {
      heif_image_release(img);
    }
    if (handle) {
      heif_image_handle_release(handle);
    }
    heif_context_free(ctx);
    free(buf);
    return 1;
  }

  if (img) {
    heif_image_release(img);
  }
  if (handle) {
    heif_image_handle_release(handle);
  }
  heif_context_free(ctx);
  free(buf);
  return 0;
}
