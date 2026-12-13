/* Decode a HEIF the same way libvips 8.14 heifload does, then check that
 * overlay compositing did not blend bytes from outside the alpha plane.
 *
 * Exit 0: decode finished and every output sample matches an in-bounds
 *         composite (here, a zero alpha plane on a zero background).
 * Exit 4: the library refused the file without a sanitizer fault.
 * Any other exit, including an AddressSanitizer abort, is a failure.
 */
#include <libheif/heif.h>

#include <stdio.h>
#include <stdlib.h>

static int read_file(const char *path, void **buf, size_t *len)
{
  FILE *f = fopen(path, "rb");
  long n;
  if (!f) {
    perror(path);
    return 2;
  }
  if (fseek(f, 0, SEEK_END) != 0) {
    fclose(f);
    return 2;
  }
  n = ftell(f);
  if (n < 0) {
    fclose(f);
    return 2;
  }
  if (fseek(f, 0, SEEK_SET) != 0) {
    fclose(f);
    return 2;
  }
  *buf = malloc((size_t) n);
  if (!*buf) {
    fclose(f);
    return 2;
  }
  if (fread(*buf, 1, (size_t) n, f) != (size_t) n) {
    fclose(f);
    free(*buf);
    return 2;
  }
  fclose(f);
  *len = (size_t) n;
  return 0;
}

int main(int argc, char **argv)
{
  void *buf = NULL;
  size_t n = 0;
  struct heif_context *ctx;
  struct heif_image_handle *handle = NULL;
  struct heif_image *img = NULL;
  struct heif_error err;
  int bits;
  int width;
  int height;
  int stride = 0;
  int bytes_per_pixel;
  int nonzero = 0;
  int y;
  int x;
  const uint8_t *plane;
  enum heif_chroma chroma;
  int rc;

  if (argc != 2) {
    fprintf(stderr, "usage: %s overlay.heif\n", argv[0]);
    return 2;
  }
  rc = read_file(argv[1], &buf, &n);
  if (rc) {
    return rc;
  }

  ctx = heif_context_alloc();
  err = heif_context_read_from_memory_without_copy(ctx, buf, n, NULL);
  if (err.code) {
    fprintf(stderr, "read: %s\n", err.message);
    heif_context_free(ctx);
    free(buf);
    return 4;
  }

  err = heif_context_get_primary_image_handle(ctx, &handle);
  if (err.code) {
    fprintf(stderr, "primary: %s\n", err.message);
    heif_context_free(ctx);
    free(buf);
    return 4;
  }

  bits = heif_image_handle_get_luma_bits_per_pixel(handle);
  width = heif_image_handle_get_width(handle);
  height = heif_image_handle_get_height(handle);
  printf("handle %dx%d bits=%d\n", width, height, bits);

  /* libvips/foreign/heifload.c vips__heif_chroma + heif_decode_image. */
  if (bits <= 8) {
    chroma = heif_chroma_interleaved_RGB;
    bytes_per_pixel = 3;
  }
  else {
    chroma = heif_chroma_interleaved_RRGGBB_BE;
    bytes_per_pixel = 6;
  }

  err = heif_decode_image(handle, &img, heif_colorspace_RGB, chroma, NULL);
  if (err.code) {
    fprintf(stderr, "decode: %s\n", err.message);
    heif_image_handle_release(handle);
    heif_context_free(ctx);
    free(buf);
    return 4;
  }

  plane = heif_image_get_plane_readonly(img, heif_channel_interleaved, &stride);
  width = heif_image_get_width(img, heif_channel_interleaved);
  height = heif_image_get_height(img, heif_channel_interleaved);
  if (!plane || width < 1 || height < 1 || stride < width * bytes_per_pixel) {
    fprintf(stderr, "decoded image has no interleaved plane\n");
    heif_image_release(img);
    heif_image_handle_release(handle);
    heif_context_free(ctx);
    free(buf);
    return 4;
  }

  /* The auxiliary alpha plane and the overlay background are both zero, so
   * a composite that only reads the alpha allocation stays zero. A sample
   * taken from past that allocation shows up here. */
  for (y = 0; y < height; y++) {
    const uint8_t *row = plane + (size_t) y * (size_t) stride;
    for (x = 0; x < width * bytes_per_pixel; x++) {
      if (row[x]) {
        nonzero++;
      }
    }
  }
  printf("nonzero_bytes=%d\n", nonzero);

  heif_image_release(img);
  heif_image_handle_release(handle);
  heif_context_free(ctx);
  free(buf);
  return nonzero ? 5 : 0;
}
