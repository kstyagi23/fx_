#ifndef MUE_H
#define MUE_H
#include "ce.h"
#ifdef __cplusplus
extern "C" {
#endif
typedef CeHandle MueHandle;
typedef CeBytes MueBytes;
uint32_t mue_abi_version(void);
MueHandle *mue_create(const uint8_t *data, size_t len);
int32_t mue_apply(MueHandle *handle, const uint8_t *data, size_t len);
int32_t mue_status(const MueHandle *handle);
MueBytes mue_output(const MueHandle *handle);
void mue_free(MueHandle *handle);
#ifdef __cplusplus
}
#endif
#endif
