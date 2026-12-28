# Skills

Agent skills for work. The skill linker installs the skills, and Make and GNU
Stow install any other packages. The shared `~/workspace/AGENTS.md` comes from
[nugget](https://github.com/noizwaves/nugget).

## Install

Install Make and GNU Stow (`brew install make stow` on macOS), then run:

```sh
./install
```

Run `make all` after adding or removing files to refresh the links. To remove
this repository's links, run `make delete`.

## Packages

Each top-level directory except `skills/` is a Stow package whose contents mirror `$HOME`.
For example, `foo/bar/baz.md` installs at `~/bar/baz.md`. Names prefixed with `dot-` install with a leading dot.

Each destination should be owned by only one repository. Stow reports
conflicts with existing files or links.

## Agent skills

Store each skill at `skills/<name>/SKILL.md`. Run `make all` to link each skill
directory into both `~/.claude/skills/` and `~/.agents/skills/`, pointing directly
to this repo. Other installed skills can coexist with these links.

To link only skills, run `./link-agent-skills`. An optional argument selects a
different home directory: `./link-agent-skills /tmp/skills-home`.
Existing files and directories with the same skill name cause an error; existing
symlinks are updated. `make delete` removes only the Stow-managed links.

To preview installation in a temporary home directory:

```sh
mkdir -p /tmp/skills-home
./install TARGET=/tmp/skills-home
make delete TARGET=/tmp/skills-home
```
