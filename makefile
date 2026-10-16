PACKAGES := $(patsubst %/,%,$(wildcard */))
TARGET ?= $(HOME)

.PHONY: all delete

all:
	stow --target="$(TARGET)" --restow $(PACKAGES)

delete:
	stow --target="$(TARGET)" --delete $(PACKAGES)
