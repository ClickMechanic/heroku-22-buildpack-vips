/* Decode one HEIF with the libheif this buildpack vendors.

   expect-image: exit 0 only when the primary item decodes and the image
   size matches the item's declared size.

   allow-error: exit 0 when decoding returns an error, or when it returns
   an image whose size matches the declared size. A crash is not a clean
   exit. An image larger than the declared canvas is a failure.
*/
#include <libheif/heif.h>

#include <stdio.h>
#include <string.h>

static int sizes_match(const struct heif_image_handle *handle,
                       const struct heif_image *image) {
  int declared_w = heif_image_handle_get_width(handle);
  int declared_h = heif_image_handle_get_height(handle);
  int decoded_w = heif_image_get_primary_width(image);
  int decoded_h = heif_image_get_primary_height(image);

  if (decoded_w != declared_w || decoded_h != declared_h) {
    fprintf(stderr,
            "decoded %dx%d does not match declared canvas %dx%d\n",
            decoded_w, decoded_h, declared_w, declared_h);
    return 0;
  }

  printf("decoded %dx%d\n", decoded_w, decoded_h);
  return 1;
}

int main(int argc, char **argv) {
  if (argc != 3) {
    fprintf(stderr, "usage: %s <file.heic> <expect-image|allow-error>\n",
            argv[0]);
    return 2;
  }

  int expect_image = strcmp(argv[2], "expect-image") == 0;
  int allow_error = strcmp(argv[2], "allow-error") == 0;
  if (!expect_image && !allow_error) {
    fprintf(stderr, "unknown mode %s\n", argv[2]);
    return 2;
  }

  struct heif_context *ctx = heif_context_alloc();
  struct heif_error err = heif_context_read_from_file(ctx, argv[1], NULL);
  if (err.code != heif_error_Ok) {
    fprintf(stderr, "read failed: %s\n", err.message ? err.message : "");
    heif_context_free(ctx);
    return allow_error ? 0 : 1;
  }

  struct heif_image_handle *handle = NULL;
  err = heif_context_get_primary_image_handle(ctx, &handle);
  if (err.code != heif_error_Ok) {
    fprintf(stderr, "primary image failed: %s\n",
            err.message ? err.message : "");
    heif_context_free(ctx);
    return allow_error ? 0 : 1;
  }

  struct heif_image *image = NULL;
  err = heif_decode_image(handle, &image, heif_colorspace_undefined,
                          heif_chroma_undefined, NULL);
  int status;
  if (err.code != heif_error_Ok) {
    fprintf(stderr, "decode failed: %s\n", err.message ? err.message : "");
    status = allow_error ? 0 : 1;
  } else if (!sizes_match(handle, image)) {
    status = 1;
  } else {
    status = 0;
  }

  if (image) {
    heif_image_release(image);
  }
  heif_image_handle_release(handle);
  heif_context_free(ctx);
  return status;
}
