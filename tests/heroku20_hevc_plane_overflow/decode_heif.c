#include <libheif/heif.h>
#include <stdio.h>
#include <stdlib.h>

/* Same calls libvips 8.14.5 makes: cap the container size, read the file, decode. */
int main(int argc, char **argv) {
  if (argc != 2) return 2;
  FILE *f = fopen(argv[1], "rb");
  if (!f) return 2;
  fseek(f, 0, SEEK_END);
  long n = ftell(f);
  rewind(f);
  unsigned char *buf = malloc((size_t)n);
  if (!buf || fread(buf, 1, (size_t)n, f) != (size_t)n) return 2;
  fclose(f);

  struct heif_context *ctx = heif_context_alloc();
  heif_context_set_maximum_image_size_limit(ctx, 0x4000);
  struct heif_error err = heif_context_read_from_memory_without_copy(ctx, buf, (size_t)n, NULL);
  fprintf(stderr, "read %d.%d %s\n", err.code, err.subcode, err.message ? err.message : "");
  if (err.code != heif_error_Ok) {
    heif_context_free(ctx);
    return 0;
  }

  struct heif_image_handle *handle = NULL;
  err = heif_context_get_primary_image_handle(ctx, &handle);
  fprintf(stderr, "handle %d.%d %s\n", err.code, err.subcode, err.message ? err.message : "");
  if (err.code != heif_error_Ok) {
    heif_context_free(ctx);
    return 0;
  }
  fprintf(stderr, "container %dx%d\n",
          heif_image_handle_get_width(handle),
          heif_image_handle_get_height(handle));

  struct heif_image *img = NULL;
  struct heif_decoding_options *options = heif_decoding_options_alloc();
  err = heif_decode_image(handle, &img, heif_colorspace_RGB, heif_chroma_interleaved_RGB, options);
  heif_decoding_options_free(options);
  fprintf(stderr, "decode %d.%d %s image=%s\n", err.code, err.subcode,
          err.message ? err.message : "", img ? "yes" : "no");
  if (img) heif_image_release(img);
  heif_image_handle_release(handle);
  heif_context_free(ctx);
  return 0;
}
