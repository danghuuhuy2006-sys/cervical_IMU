#include "sdkconfig.h"

void hap_app_replay(void);
void hap_app_capture(void);

void app_main(void)
{
#if defined(CONFIG_HAP_MODE_CAPTURE)
    hap_app_capture();
#else
    hap_app_replay();
#endif
}
