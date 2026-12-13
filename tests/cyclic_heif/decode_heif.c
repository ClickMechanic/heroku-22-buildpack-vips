#include <libheif/heif.h>

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/*
 * Drive the shipped libheif the way libvips 8.14.5 heifload does:
 * read the file, take the primary image handle, ask for its dimensions
 * and luma bit depth, then decode pixels.
 *
 * Exit 0 when every call returns to the caller. A cyclic derived image
 * must not abort the process. Whether the library reports an error or
 * finishes a decode, the process has to come back.
 */
static int open_and_decode(const char *path, int query_luma)
{
  struct heif_context *ctx = heif_context_alloc();
  struct heif_error err = heif_context_read_from_file(ctx, path, NULL);
  if (err.code != heif_error_Ok) {
    fprintf(stdout, "read-returned\n");
    heif_context_free(ctx);
    return 0;
  }

  struct heif_image_handle *handle = NULL;
  err = heif_context_get_primary_image_handle(ctx, &handle);
  if (err.code != heif_error_Ok) {
    fprintf(stdout, "handle-returned\n");
    heif_context_free(ctx);
    return 0;
  }

  int width = heif_image_handle_get_width(handle);
  int height = heif_image_handle_get_height(handle);
  if (query_luma) {
    int bpp = heif_image_handle_get_luma_bits_per_pixel(handle);
    fprintf(stdout, "header-returned %d %d %d\n", width, height, bpp);
  }

  struct heif_image *img = NULL;
  err = heif_decode_image(handle, &img, heif_colorspace_RGB,
                          heif_chroma_interleaved_RGB, NULL);
  if (err.code != heif_error_Ok) {
    fprintf(stdout, "decode-returned\n");
    heif_image_handle_release(handle);
    heif_context_free(ctx);
    return 0;
  }

  fprintf(stdout, "decode-returned %d %d\n",
          heif_image_get_primary_width(img),
          heif_image_get_primary_height(img));
  heif_image_release(img);
  heif_image_handle_release(handle);
  heif_context_free(ctx);
  return 0;
}

int main(int argc, char **argv)
{
  if (argc < 2) {
    fprintf(stderr, "usage: %s <file> [--skip-luma]\n", argv[0]);
    return 2;
  }
  int query_luma = 1;
  if (argc > 2 && strcmp(argv[2], "--skip-luma") == 0) {
    query_luma = 0;
  }
  return open_and_decode(argv[1], query_luma);
}
