/* Decode one HEIF with the same default options libvips 8.14 heifload uses:
 * heif_decoding_options_alloc(), which leaves ignore_transformations false.
 */
#include <libheif/heif.h>

#include <stdint.h>
#include <stdio.h>
#include <time.h>

static double now_sec(void)
{
  struct timespec ts;
  clock_gettime(CLOCK_MONOTONIC, &ts);
  return (double) ts.tv_sec + (double) ts.tv_nsec / 1e9;
}

static uint64_t fnv1a(uint64_t hash, const uint8_t* p, size_t n)
{
  size_t i;
  for (i = 0; i < n; i++) {
    hash ^= p[i];
    hash *= 1099511628211ULL;
  }
  return hash;
}

static uint64_t hash_image(const struct heif_image* img)
{
  static const enum heif_channel channels[] = {
    heif_channel_Y, heif_channel_Cb, heif_channel_Cr,
    heif_channel_R, heif_channel_G, heif_channel_B,
    heif_channel_Alpha, heif_channel_interleaved
  };
  uint64_t hash = 14695981039346656037ULL;
  size_t c;

  for (c = 0; c < sizeof(channels) / sizeof(channels[0]); c++) {
    int stride = 0;
    int y;
    int height;
    int width;
    const uint8_t* plane;

    if (!heif_image_has_channel(img, channels[c])) {
      continue;
    }
    plane = heif_image_get_plane_readonly(img, channels[c], &stride);
    if (!plane) {
      continue;
    }
    width = heif_image_get_width(img, channels[c]);
    height = heif_image_get_height(img, channels[c]);
    hash = fnv1a(hash, (const uint8_t*) &width, sizeof(width));
    hash = fnv1a(hash, (const uint8_t*) &height, sizeof(height));
    for (y = 0; y < height; y++) {
      hash = fnv1a(hash, plane + (size_t) y * (size_t) stride, (size_t) width);
    }
  }
  return hash;
}

int main(int argc, char** argv)
{
  struct heif_context* ctx;
  struct heif_error err;
  struct heif_image_handle* handle = NULL;
  struct heif_decoding_options* options;
  struct heif_image* img = NULL;
  double t0;
  double elapsed;
  int ignore;

  if (argc != 2) {
    fprintf(stderr, "usage: %s file.heic\n", argv[0]);
    return 2;
  }

  ctx = heif_context_alloc();
  err = heif_context_read_from_file(ctx, argv[1], NULL);
  if (err.code != heif_error_Ok) {
    printf("status=error phase=read code=%d sub=%d seconds=0 message=%s\n",
           err.code, err.subcode, err.message);
    heif_context_free(ctx);
    return 0;
  }

  err = heif_context_get_primary_image_handle(ctx, &handle);
  if (err.code != heif_error_Ok) {
    printf("status=error phase=handle code=%d sub=%d seconds=0 message=%s\n",
           err.code, err.subcode, err.message);
    heif_context_free(ctx);
    return 0;
  }

  options = heif_decoding_options_alloc();
  ignore = options->ignore_transformations;
  t0 = now_sec();
  err = heif_decode_image(handle, &img,
                          heif_colorspace_undefined,
                          heif_chroma_undefined,
                          options);
  elapsed = now_sec() - t0;
  heif_decoding_options_free(options);

  if (err.code != heif_error_Ok) {
    printf("status=error phase=decode code=%d sub=%d seconds=%.6f ignore_transformations=%d handle=%dx%d message=%s\n",
           err.code, err.subcode, elapsed, ignore,
           heif_image_handle_get_width(handle),
           heif_image_handle_get_height(handle),
           err.message);
    heif_image_handle_release(handle);
    heif_context_free(ctx);
    return 0;
  }

  printf("status=ok code=0 sub=0 seconds=%.6f ignore_transformations=%d handle=%dx%d image=%dx%d checksum=%llu\n",
         elapsed, ignore,
         heif_image_handle_get_width(handle),
         heif_image_handle_get_height(handle),
         heif_image_get_primary_width(img),
         heif_image_get_primary_height(img),
         (unsigned long long) hash_image(img));

  heif_image_release(img);
  heif_image_handle_release(handle);
  heif_context_free(ctx);
  return 0;
}
