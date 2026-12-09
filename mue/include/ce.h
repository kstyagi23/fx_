#ifndef CE_H
#define CE_H

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct CeHandle CeHandle;
typedef struct {
    const uint8_t *data;
    size_t len;
} CeBytes;

uint32_t ce_abi_version(void);

/* Creation input: {"config":{"model":"...","instructions":"..."},"tools":[]}.
 * Always inspect ce_status and ce_output. Free even an error-bearing handle. */
CeHandle *ce_create(const uint8_t *data, size_t len);

/* One operation per call. No concurrent operations on the same handle.
 * Returns 0 success, 1 error, 2 null handle, 3 contained internal panic. */
int32_t ce_apply(CeHandle *handle, const uint8_t *data, size_t len);
int32_t ce_status(const CeHandle *handle);

/* Borrowed bytes: valid until the next ce_apply or ce_free. Do not free them. */
CeBytes ce_output(const CeHandle *handle);
void ce_free(CeHandle *handle);

#ifdef __cplusplus
}
#endif
#endif
