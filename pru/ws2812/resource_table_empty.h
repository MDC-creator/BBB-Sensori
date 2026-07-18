#ifndef _RSC_TABLE_EMPTY_H_
#define _RSC_TABLE_EMPTY_H_

#include <stddef.h>
#include <rsc_types.h>

struct my_resource_table {
	struct resource_table base;
	uint32_t offset[1];
};

#pragma DATA_SECTION(pru_remoteproc_ResourceTable, ".resource_table")
#pragma RETAIN(pru_remoteproc_ResourceTable)
struct my_resource_table pru_remoteproc_ResourceTable = {
	1,    /* Version der Resource-Table */
	0,    /* Anzahl Eintraege */
	0, 0, /* reserviert, muss 0 sein */
	0,    /* offset[0] */
};

#endif /* _RSC_TABLE_EMPTY_H_ */
