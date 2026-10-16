# Work dotfiles

A small set of work-specific dotfiles, managed with Make and GNU Stow alongside
`../dotfiles`.

## Install

Install Make and GNU Stow (`brew install make stow` on macOS), then run:

```sh
./install
```

Run `make all` after adding or removing files to refresh the links. To remove
this repository's links, run `make delete`.

## Packages

Each top-level directory is a Stow package whose contents mirror `$HOME`.
For example, `workspace/workspace/AGENTS.md` installs at
`~/workspace/AGENTS.md`. Names prefixed with `dot-` install with a leading dot.

Move selected work-specific files from `../dotfiles` into packages here.
Remove their old Stow links with `make delete` in `../dotfiles` before moving
them, then run `make all` in both repositories. Each destination should be owned
by only one repository; Stow reports conflicts with existing files or links.

To preview installation in a temporary home directory:

```sh
mkdir -p /tmp/dotfiles-work-home
./install TARGET=/tmp/dotfiles-work-home
make delete TARGET=/tmp/dotfiles-work-home
```
