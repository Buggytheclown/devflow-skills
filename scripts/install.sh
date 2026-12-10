#!/usr/bin/env bash
set -euo pipefail

if (( $# > 1 )); then
  printf 'Usage: %s [skills-directory]\n' "$0" >&2
  exit 2
fi

repo_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)"
target_dir="${1:-$HOME/.agents/skills}"
shopt -s nullglob
retired_names=(
  devflow-make-spec devflow-check-spec devflow-make-plan devflow-check-plan
  devflow-make-diff devflow-diff-from-spec devflow-diff-review-fix
  devflow-explain devflow-simplify
)
skill_dirs=()
for source_dir in "$repo_dir"/skills/devflow-*; do
  if [[ ! -f "$source_dir/SKILL.md" ]]; then
    # Git can leave untracked files (e.g. __pycache__) in renamed folders.
    for name in "${retired_names[@]}"; do
      [[ "${source_dir##*/}" == "$name" ]] && continue 2
    done
    printf 'Missing SKILL.md: %s\n' "$source_dir" >&2
    exit 1
  fi
  skill_dirs+=("$source_dir")
done

if (( ${#skill_dirs[@]} == 0 )); then
  printf 'No devflow skills found in %s/skills\n' "$repo_dir" >&2
  exit 1
fi

# Check every destination before creating any links.
for source_dir in "${skill_dirs[@]}"; do
  destination="$target_dir/${source_dir##*/}"
  if [[ -L "$destination" && "$(readlink "$destination")" == "$source_dir" ]]; then
    continue
  fi
  if [[ -e "$destination" || -L "$destination" ]]; then
    printf 'Installation stopped: destination already exists: %s\n' "$destination" >&2
    exit 1
  fi
done

mkdir -p -- "$target_dir"
for source_dir in "${skill_dirs[@]}"; do
  destination="$target_dir/${source_dir##*/}"
  if [[ -L "$destination" && "$(readlink "$destination")" == "$source_dir" ]]; then
    printf 'Already installed: %s\n' "${source_dir##*/}"
  else
    ln -s -- "$source_dir" "$destination"
    printf 'Installed: %s\n' "${source_dir##*/}"
  fi
done

# Retire only absolute links created by earlier installs from this checkout.
for name in "${retired_names[@]}"; do
  destination="$target_dir/$name"
  if [[ -L "$destination" && "$(readlink "$destination")" == "$repo_dir/skills/$name" && ! -f "$destination/SKILL.md" ]]; then
    unlink "$destination"
    printf 'Removed obsolete link: %s\n' "$name"
  fi
done
