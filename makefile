PACKAGES := $(filter-out skills,$(patsubst %/,%,$(wildcard */)))
TARGET ?= $(HOME)

.PHONY: all delete

all:
	$(if $(PACKAGES),stow --target="$(TARGET)" --restow $(PACKAGES))
	./link-agent-skills "$(TARGET)"

delete:
	$(if $(PACKAGES),stow --target="$(TARGET)" --delete $(PACKAGES))
