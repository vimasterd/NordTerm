/* Test-only observer: leave CUPS behavior unchanged and record enumerated fixture queues. */
#define _GNU_SOURCE
#include <cups/cups.h>
#include <dlfcn.h>
#include <stdio.h>
static void record(int count, cups_dest_t *dest) {
 FILE *f=fopen("/out/rdp-printers.log","a");
 if (!f) return;
 for(int i=0;i<count;i++) fprintf(f,"%s\n",dest[i].name);
 fclose(f);
}
int cupsGetDests(cups_dest_t **dest) {
 int (*original)(cups_dest_t **)=dlsym(RTLD_NEXT,"cupsGetDests");
 int count=original(dest);record(count,*dest);return count;
}
int cupsGetDests2(http_t *http,cups_dest_t **dest) {
 int (*original)(http_t *,cups_dest_t **)=dlsym(RTLD_NEXT,"cupsGetDests2");
 int count=original(http,dest);record(count,*dest);return count;
}
