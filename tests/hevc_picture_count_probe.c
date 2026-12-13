/* Load one HEIF buffer with the libheif that this buildpack vendors and
 * print the decode result. Decoder-call counts come from the preload helper.
 */
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <libheif/heif.h>

static uint8_t *read_file(const char *path, size_t *size)
{
  FILE *f = fopen(path, "rb");
  if (!f) {
    return NULL;
  }
  if (fseek(f, 0, SEEK_END) != 0) {
    fclose(f);
    return NULL;
  }
  long len = ftell(f);
  if (len < 0) {
    fclose(f);
    return NULL;
  }
  if (fseek(f, 0, SEEK_SET) != 0) {
    fclose(f);
    return NULL;
  }
  uint8_t *buf = malloc((size_t) len);
  if (!buf) {
    fclose(f);
    return NULL;
  }
  if (fread(buf, 1, (size_t) len, f) != (size_t) len) {
    free(buf);
    fclose(f);
    return NULL;
  }
  fclose(f);
  *size = (size_t) len;
  return buf;
}

int main(int argc, char **argv)
{
  if (argc != 2) {
    fprintf(stderr, "usage: %s file.heic\n", argv[0]);
    return 2;
  }

  size_t size = 0;
  uint8_t *buf = read_file(argv[1], &size);
  if (!buf) {
    fprintf(stderr, "could not read %s\n", argv[1]);
    return 2;
  }

  struct heif_context *ctx = heif_context_alloc();
  struct heif_error err = heif_context_read_from_memory(ctx, buf, size, NULL);
  free(buf);
  if (err.code != heif_error_Ok) {
    printf("top=0 handle_w=0 handle_h=0 decode_code=%d decode_sub=%d img_w=-1 img_h=-1 pixel=-1,-1,-1\n",
           err.code, err.subcode);
    heif_context_free(ctx);
    return 0;
  }

  struct heif_image_handle *handle = NULL;
  err = heif_context_get_primary_image_handle(ctx, &handle);
  if (err.code != heif_error_Ok) {
    printf("top=%d handle_w=0 handle_h=0 decode_code=%d decode_sub=%d img_w=-1 img_h=-1 pixel=-1,-1,-1\n",
           heif_context_get_number_of_top_level_images(ctx), err.code, err.subcode);
    heif_context_free(ctx);
    return 0;
  }

  int top = heif_context_get_number_of_top_level_images(ctx);
  int handle_w = heif_image_handle_get_width(handle);
  int handle_h = heif_image_handle_get_height(handle);

  struct heif_image *img = NULL;
  err = heif_decode_image(handle, &img, heif_colorspace_RGB,
                          heif_chroma_interleaved_RGB, NULL);
  int img_w = -1, img_h = -1, r = -1, g = -1, b = -1;
  if (err.code == heif_error_Ok && img) {
    img_w = heif_image_get_width(img, heif_channel_interleaved);
    img_h = heif_image_get_height(img, heif_channel_interleaved);
    int stride = 0;
    const uint8_t *p = heif_image_get_plane_readonly(img, heif_channel_interleaved, &stride);
    if (p && img_w > 0 && img_h > 0 && stride >= 3) {
      r = p[0];
      g = p[1];
      b = p[2];
    }
    heif_image_release(img);
  }

  printf("top=%d handle_w=%d handle_h=%d decode_code=%d decode_sub=%d img_w=%d img_h=%d pixel=%d,%d,%d\n",
         top, handle_w, handle_h, err.code, err.subcode, img_w, img_h, r, g, b);

  heif_image_handle_release(handle);
  heif_context_free(ctx);
  return 0;
}
