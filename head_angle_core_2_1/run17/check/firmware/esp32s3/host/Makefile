# Biên dịch thiết bị giả trên máy tính bằng đúng lõi C và main/hap_replay.c của firmware.
CORE = ../../../c/components/head_angle_core
SRCS = $(wildcard $(CORE)/src/*.c) ../main/hap_replay.c

fake_device: fake_device.c $(SRCS) ../main/hap_replay.h
	gcc -std=c99 -O2 -ffp-contract=off -Wall -Wextra -I$(CORE)/include -I../main -o $@ fake_device.c $(SRCS) -lm

clean:
	rm -f fake_device
