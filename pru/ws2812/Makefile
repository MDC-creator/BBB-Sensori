ifndef PRU_CGT
define ERROR_BODY

*******************************************************************************
PRU_CGT not set. Example:
  export PRU_CGT=/usr/share/ti/cgt-pru
*******************************************************************************

endef

endif

MKFILE_PATH := $(abspath $(lastword $(MAKEFILE_LIST)))
CURRENT_DIR := $(notdir $(patsubst %/,%,$(dir $(MKFILE_PATH))))
PROJ_NAME=$(CURRENT_DIR)
LINKER_COMMAND_FILE=./AM335x_PRU.cmd
LIBS=
INCLUDE=--include_path=/usr/lib/ti/pru-software-support-package-v6.3/include         --include_path=/usr/lib/ti/pru-software-support-package-v6.3/include/am335x
STACK_SIZE=0x100
HEAP_SIZE=0x100
GEN_DIR=gen

CFLAGS=-v3 -O2 --display_error_number --endian=little --hardware_mac=on        --obj_directory=$(GEN_DIR) --pp_directory=$(GEN_DIR) -ppd -ppa
LFLAGS=--reread_libs --warn_sections        --stack_size=$(STACK_SIZE) --heap_size=$(HEAP_SIZE)

TARGET=$(GEN_DIR)/$(PROJ_NAME).out
MAP=$(GEN_DIR)/$(PROJ_NAME).map
SOURCES=$(wildcard *.c)
OBJECTS=$(patsubst %,$(GEN_DIR)/%,$(SOURCES:.c=.object))

all: printStart $(TARGET) printEnd

printStart:
	@echo 'Baue PRU1 WS2812 Firmware: $(PROJ_NAME)'

printEnd:
	@echo 'Fertig: $(TARGET)'

$(TARGET): $(OBJECTS) $(LINKER_COMMAND_FILE)
	$(PRU_CGT)/bin/clpru $(CFLAGS) -z 	  -i$(PRU_CGT)/lib -i$(PRU_CGT)/include $(LFLAGS) 	  -o $(TARGET) $(OBJECTS) -m$(MAP) 	  $(LINKER_COMMAND_FILE) --library=libc.a $(LIBS)

$(GEN_DIR)/%.object: %.c
	@mkdir -p $(GEN_DIR)
	$(PRU_CGT)/bin/clpru --include_path=$(PRU_CGT)/include $(INCLUDE) $(CFLAGS) -fe $@ $<

.PHONY: all clean
clean:
	@rm -rf $(GEN_DIR)

-include $(OBJECTS:%.object=%.pp)
