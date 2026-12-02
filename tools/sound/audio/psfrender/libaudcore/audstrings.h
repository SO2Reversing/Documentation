#pragma once
#include <strings.h>
static inline int strcmp_nocase(const char *a, const char *b, int len = -1) { return len < 0 ? strcasecmp(a, b) : strncasecmp(a, b, len); }
