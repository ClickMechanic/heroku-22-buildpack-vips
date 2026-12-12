#include <libheif/heif.h>
#include <stdio.h>
#include <stdlib.h>

/*
 * Decode one HEIC through the libheif that the heroku-20 archive ships.
 * libvips 8.14.5 reaches this same call from vips_foreign_load_heif_generate.
 * A clean return, including a decoder error, is success for this harness.
 * An out-of-bounds store aborts the process under AddressSanitizer.
 */
int main(int argc, char** argv) {
  if (argc != 2) {
    fprintf(stderr, "usage: %s <file.heic>\n", argv[0]);
    return 2;
  }

  struct heif_context* ctx = heif_context_alloc();
  struct heif_error err = heif_context_read_from_file(ctx, argv[1], NULL);
  if (err.code) {
    fprintf(stderr, "read failed code %d sub %d msg %s\n", err.code, err.subcode,
            err.message ? err.message : "");
    heif_context_free(ctx);
    return 2;
  }

  struct heif_image_handle* handle = NULL;
  err = heif_context_get_primary_image_handle(ctx, &handle);
  if (err.code) {
    fprintf(stderr, "primary image failed code %d sub %d msg %s\n", err.code, err.subcode,
            err.message ? err.message : "");
    heif_context_free(ctx);
    return 2;
  }

  struct heif_image* img = NULL;
  err = heif_decode_image(handle, &img, heif_colorspace_RGB,
                          heif_chroma_interleaved_RGB, NULL);
  fprintf(stderr, "decode code %d sub %d msg %s\n", err.code, err.subcode,
          err.message ? err.message : "");
  if (img) {
    fprintf(stderr, "image %dx%d\n", heif_image_get_primary_width(img),
            heif_image_get_primary_height(img));
    heif_image_release(img);
  }
  heif_image_handle_release(handle);
  heif_context_free(ctx);
  return 0;
}
