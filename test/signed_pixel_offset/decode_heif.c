#include <libheif/heif.h>
#include <stdio.h>

/*
 * Decode one HEIC the way libvips 8.14.5 does on this buildpack:
 * set the image-size limit to 16384, then heif_decode_image.
 * libvips calls both of those (heifload.c). The limit is enforced on the
 * container 'ispe' box. This program does not add a second check.
 */
int main(int argc, char **argv) {
  if (argc < 2) {
    return 2;
  }

  struct heif_context *ctx = heif_context_alloc();
  heif_context_set_maximum_image_size_limit(ctx, 16384);

  struct heif_error err = heif_context_read_from_file(ctx, argv[1], NULL);
  fprintf(stderr, "read %d/%d %s\n", err.code, err.subcode,
          err.message ? err.message : "");
  if (err.code != heif_error_Ok) {
    heif_context_free(ctx);
    return 1;
  }

  struct heif_image_handle *handle = NULL;
  err = heif_context_get_primary_image_handle(ctx, &handle);
  fprintf(stderr, "primary %d/%d %s\n", err.code, err.subcode,
          err.message ? err.message : "");
  if (err.code != heif_error_Ok) {
    heif_context_free(ctx);
    return 1;
  }

  fprintf(stderr, "ispe %d x %d\n", heif_image_handle_get_width(handle),
          heif_image_handle_get_height(handle));

  struct heif_image *img = NULL;
  err = heif_decode_image(handle, &img, heif_colorspace_undefined,
                          heif_chroma_undefined, NULL);
  fprintf(stderr, "decode %d/%d %s\n", err.code, err.subcode,
          err.message ? err.message : "");

  if (img) {
    heif_image_release(img);
  }
  heif_image_handle_release(handle);
  heif_context_free(ctx);
  return err.code == heif_error_Ok ? 0 : 1;
}
