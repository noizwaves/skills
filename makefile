PACKAGES := $(filter-out skills,$(patsubst %/,%,$(wildcard */)))
TARGET ?= $(HOME)

.PHONY: all delete

all:
	stow --target="$(TARGET)" --restow $(PACKAGES)
	./link-agent-skills "$(TARGET)"

delete:
	stow --target="$(TARGET)" --delete $(PACKAGES)
