#include <libheif/heif.h>

#include <stdio.h>
#include <stdlib.h>

/* Same cap libvips 8.14 applies before heif_decode_image (0x4000). */
enum { VIPS_HEIF_MAX_EDGE = 0x4000 };

static unsigned char *read_file(const char *path, size_t *size)
{
  FILE *f = fopen(path, "rb");
  long n;
  unsigned char *buf;

  if (!f) {
    perror(path);
    return NULL;
  }
  if (fseek(f, 0, SEEK_END) != 0) {
    fclose(f);
    return NULL;
  }
  n = ftell(f);
  if (n < 0) {
    fclose(f);
    return NULL;
  }
  if (fseek(f, 0, SEEK_SET) != 0) {
    fclose(f);
    return NULL;
  }
  buf = malloc((size_t) n);
  if (!buf || fread(buf, 1, (size_t) n, f) != (size_t) n) {
    fprintf(stderr, "read failed\n");
    fclose(f);
    free(buf);
    return NULL;
  }
  fclose(f);
  *size = (size_t) n;
  return buf;
}

int main(int argc, char **argv)
{
  size_t size = 0;
  unsigned char *buf;
  struct heif_context *ctx;
  struct heif_image_handle *handle = NULL;
  struct heif_image *img = NULL;
  struct heif_error err;

  if (argc != 2)
    return 2;

  buf = read_file(argv[1], &size);
  if (!buf)
    return 2;

  fprintf(stderr, "libheif %s\n", heif_get_version());
  ctx = heif_context_alloc();
  heif_context_set_maximum_image_size_limit(ctx, VIPS_HEIF_MAX_EDGE);
  err = heif_context_read_from_memory(ctx, buf, size, NULL);
  if (err.code) {
    printf("read_error %d %d %s\n", err.code, err.subcode,
           err.message ? err.message : "");
    heif_context_free(ctx);
    free(buf);
    return 0;
  }

  err = heif_context_get_primary_image_handle(ctx, &handle);
  if (err.code) {
    printf("handle_error %d %d %s\n", err.code, err.subcode,
           err.message ? err.message : "");
    heif_context_free(ctx);
    free(buf);
    return 0;
  }

  /* libvips heifload asks for interleaved RGB, which decodes the primary
   * item. A grid or overlay primary item expands every tile reference inside
   * that call.
   */
  err = heif_decode_image(handle, &img, heif_colorspace_RGB,
                          heif_chroma_interleaved_RGB, NULL);
  if (err.code) {
    printf("decode_error %d %d %s\n", err.code, err.subcode,
           err.message ? err.message : "");
  } else {
    printf("decode_ok %d %d\n",
           heif_image_get_width(img, heif_channel_interleaved),
           heif_image_get_height(img, heif_channel_interleaved));
    heif_image_release(img);
  }

  heif_image_handle_release(handle);
  heif_context_free(ctx);
  free(buf);
  return 0;
}
