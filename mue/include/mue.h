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

/* Pure control-plane ABI 1. The host supplies caller identity and time,
 * checkpoints engines/control state, and performs all returned effects. */
typedef struct MueControlHandle MueControlHandle;
uint32_t mue_control_abi_version(void);
MueControlHandle *mue_control_create(const uint8_t *data, size_t len);
int32_t mue_control_apply(MueControlHandle *handle, const uint8_t *data, size_t len);
int32_t mue_control_status(const MueControlHandle *handle);
MueBytes mue_control_output(const MueControlHandle *handle);
void mue_control_free(MueControlHandle *handle);
#ifdef __cplusplus
}
#endif
#endif
