#!/usr/bin/env python3
"""
depconflict - Pre-install dependency conflict predictor for Python packages.

Predicts whether adding a new package will cause version conflicts with your
existing dependencies BEFORE you install anything.
"""

import argparse
import json
import re
import sys
import urllib.request
import urllib.error
from typing import Dict, List, Optional, Set, Tuple
from dataclasses import dataclass, field


@dataclass
class Version:
    """PEP 440 version representation."""
    epoch: int = 0
    release: Tuple[int, ...] = ()
    pre: Optional[Tuple[str, int]] = None
    post: Optional[int] = None
    dev: Optional[int] = None
    local: Optional[str] = None
    
    def __str__(self):
        s = ".".join(str(x) for x in self.release)
        if self.epoch:
            s = f"{self.epoch}!{s}"
        if self.pre:
            s += f"{self.pre[0]}{self.pre[1]}"
        if self.post is not None:
            s += f".post{self.post}"
        if self.dev is not None:
            s += f".dev{self.dev}"
        if self.local:
            s += f"+{self.local}"
        return s
    
    def __lt__(self, other):
        if self.epoch != other.epoch:
            return self.epoch < other.epoch
        if self.release != other.release:
            return self.release < other.release
        # Pre-release versions sort before final versions
        if self.pre is None and other.pre is not None:
            return False
        if self.pre is not None and other.pre is None:
            return True
        if self.pre != other.pre:
            return self.pre < other.pre
        # Post-release versions sort after final versions
        if self.post is None and other.post is not None:
            return True
        if self.post is not None and other.post is None:
            return False
        if self.post != other.post:
            return self.post < other.post
        # Dev versions sort before everything at same release level
        if self.dev is None and other.dev is not None:
            return False
        if self.dev is not None and other.dev is None:
            return True
        if self.dev != other.dev:
            return self.dev < other.dev
        return False
    
    def __le__(self, other):
        return self == other or self < other
    
    def __gt__(self, other):
        return not self <= other
    
    def __ge__(self, other):
        return not self < other
    
    def __eq__(self, other):
        return (self.epoch == other.epoch and
                self.release == other.release and
                self.pre == other.pre and
                self.post == other.post and
                self.dev == other.dev)
    
    def __ne__(self, other):
        return not self == other
    
    def __hash__(self):
        return hash((self.epoch, self.release, self.pre, self.post, self.dev, self.local))


def parse_version(version_str: str) -> Optional[Version]:
    """Parse a PEP 440 version string."""
    if not version_str:
        return None
    
    version_str = version_str.strip()
    
    # PEP 440 version pattern (simplified)
    pattern = r'^(?:(?P<epoch>\d+)!)?(?P<release>\d+(?:\.\d+)*)(?P<pre>(?:a|alpha|b|beta|rc|c)(?:\d+))?(?P<post>(?:\.post|\.p|-)\d+)?(?P<dev>\.dev\d+)?(?:\+(?P<local>[a-zA-Z0-9.]+))?$'
    
    match = re.match(pattern, version_str, re.IGNORECASE)
    if not match:
        return None
    
    epoch = int(match.group('epoch') or 0)
    release = tuple(int(x) for x in match.group('release').split('.'))
    
    pre = None
    if match.group('pre'):
        pre_str = match.group('pre').lower()
        # Normalize pre-release labels
        for label in ['alpha', 'a']:
            if pre_str.startswith(label):
                pre_num = pre_str[len(label):]
                pre = ('a', int(pre_num) if pre_num else 0)
                break
        for label in ['beta', 'b']:
            if pre_str.startswith(label):
                pre_num = pre_str[len(label):]
                pre = ('b', int(pre_num) if pre_num else 0)
                break
        for label in ['rc', 'c']:
            if pre_str.startswith(label):
                pre_num = pre_str[len(label):]
                pre = ('rc', int(pre_num) if pre_num else 0)
                break
    
    post = None
    if match.group('post'):
        post_str = match.group('post')
        post = int(re.search(r'\d+', post_str).group())
    
    dev = None
    if match.group('dev'):
        dev_str = match.group('dev')
        dev = int(re.search(r'\d+', dev_str).group())
    
    local = match.group('local')
    
    return Version(epoch=epoch, release=release, pre=pre, post=post, dev=dev, local=local)


@dataclass
class VersionConstraint:
    """A version constraint like >=1.2.0 or !=1.5.0."""
    operator: str
    version: Version
    
    def check(self, version: Version) -> bool:
        """Check if a version satisfies this constraint."""
        if self.operator == '==':
            return version == self.version
        elif self.operator == '!=':
            return version != self.version
        elif self.operator == '>=':
            return version >= self.version
        elif self.operator == '>':
            return version > self.version
        elif self.operator == '<=':
            return version <= self.version
        elif self.operator == '<':
            return version < self.version
        elif self.operator == '~=':
            # Compatible release: ~=1.2.3 means >=1.2.3,<1.3.0
            if version < self.version:
                return False
            # Check that all segments match except the last
            if len(self.version.release) < 2:
                return False
            base = self.version.release[:-1]
            limit = base + (self.version.release[-2] + 1,)
            limit_version = Version(release=limit)
            return version < limit_version
        return False


@dataclass
class Requirement:
    """A package requirement with version constraints."""
    name: str
    constraints: List[VersionConstraint] = field(default_factory=list)
    extras: List[str] = field(default_factory=list)
    marker: Optional[str] = None
    
    def satisfies(self, version: Version) -> bool:
        """Check if a version satisfies all constraints."""
        if not self.constraints:
            return True
        return all(c.check(version) for c in self.constraints)
    
    def __str__(self):
        s = self.name
        if self.constraints:
            s += ",".join(f"{c.operator}{c.version}" for c in self.constraints)
        return s


def parse_requirement(req_str: str) -> Optional[Requirement]:
    """Parse a requirement string like 'package>=1.2.0,<2.0'."""
    if not req_str or req_str.strip().startswith('#'):
        return None
    
    req_str = req_str.strip()
    
    # Remove environment markers (e.g., ; python_version >= "3.8")
    if ';' in req_str:
        req_str, marker = req_str.split(';', 1)
        req_str = req_str.strip()
    
    # Handle URLs (skip them)
    if '://' in req_str or req_str.startswith('git+'):
        return None
    
    # Parse package name with optional extras: package[extra1,extra2]
    extras = []
    if '[' in req_str:
        name_part, extras_part = req_str.split('[', 1)
        extras_part = extras_part.rstrip(']')
        extras = [e.strip() for e in extras_part.split(',')]
        req_str = name_part + extras_part.split(']', 1)[1] if ']' in extras_part else name_part
    
    # Parse version constraints
    # Operators: ==, !=, >=, >, <=, <, ~=
    constraint_pattern = r'(==|!=|>=|>|<=|<|~=)([^\s,]+)'
    matches = re.findall(constraint_pattern, req_str)
    
    # Extract package name (everything before first operator)
    name = re.split(r'(==|!=|>=|>|<=|<|~=)', req_str)[0].strip()
    if '[' in name:
        name = name.split('[')[0]
    
    if not name:
        return None
    
    constraints = []
    for op, ver_str in matches:
        version = parse_version(ver_str.strip())
        if version:
            constraints.append(VersionConstraint(op, version))
    
    return Requirement(name=name, constraints=constraints, extras=extras)


def parse_requirements_txt(file_path: str) -> List[Requirement]:
    """Parse a requirements.txt file."""
    requirements = []
    try:
        with open(file_path, 'r') as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith('#'):
                    req = parse_requirement(line)
                    if req:
                        requirements.append(req)
    except FileNotFoundError:
        pass
    return requirements


def parse_pyproject_toml(file_path: str) -> List[Requirement]:
    """Parse dependencies from pyproject.toml (basic TOML parsing)."""
    requirements = []
    try:
        with open(file_path, 'r') as f:
            content = f.read()
        
        # Very basic TOML parsing for [project.dependencies]
        # This is simplified and won't handle all TOML edge cases
        in_deps = False
        for line in content.split('\n'):
            line = line.strip()
            
            if line == '[project.dependencies]' or line == 'dependencies = [':
                in_deps = True
                continue
            
            if in_deps:
                if line.startswith('[') or line == ']':
                    in_deps = False
                    continue
                
                # Extract dependency string from quotes
                match = re.search(r'["\']([^"\']+)["\']', line)
                if match:
                    dep_str = match.group(1)
                    req = parse_requirement(dep_str)
                    if req:
                        requirements.append(req)
    except FileNotFoundError:
        pass
    return requirements


class PyPICache:
    """Cache for PyPI API responses."""
    
    def __init__(self, timeout: int = 10):
        self.cache: Dict[str, dict] = {}
        self.timeout = timeout
    
    def fetch_package_info(self, package: str, version: Optional[str] = None) -> Optional[dict]:
        """Fetch package info from PyPI JSON API."""
        cache_key = f"{package}:{version or 'latest'}"
        
        if cache_key in self.cache:
            return self.cache[cache_key]
        
        if version:
            url = f"https://pypi.org/pypi/{package}/{version}/json"
        else:
            url = f"https://pypi.org/pypi/{package}/json"
        
        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'depconflict/1.0'})
            with urllib.request.urlopen(req, timeout=self.timeout) as response:
                data = json.loads(response.read().decode('utf-8'))
                self.cache[cache_key] = data
                return data
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            raise
        except Exception:
            return None


def extract_dependencies(package_info: dict) -> List[Requirement]:
    """Extract dependencies from PyPI package info."""
    if not package_info or 'info' not in package_info:
        return []
    
    requires_dist = package_info['info'].get('requires_dist', [])
    if not requires_dist:
        return []
    
    requirements = []
    for req_str in requires_dist:
        req = parse_requirement(req_str)
        if req:
            requirements.append(req)
    
    return requirements


@dataclass
class ConflictInfo:
    """Information about a dependency conflict."""
    package: str
    existing_constraints: List[str]
    new_constraints: List[str]
    compatible: bool
    is_new: bool = False


class DependencyResolver:
    """Resolve and check dependencies for conflicts."""
    
    def __init__(self, pypi_cache: PyPICache, max_depth: int = 3):
        self.pypi_cache = pypi_cache
        self.max_depth = max_depth
        self.visited: Set[str] = set()
        self.all_requirements: Dict[str, List[Requirement]] = {}
    
    def resolve(self, package: str, version: Optional[str], depth: int = 0) -> bool:
        """Recursively resolve dependencies."""
        if depth > self.max_depth:
            return True
        
        cache_key = f"{package}:{version or 'latest'}"
        if cache_key in self.visited:
            return True  # Avoid circular dependencies
        
        self.visited.add(cache_key)
        
        # Fetch package info
        package_info = self.pypi_cache.fetch_package_info(package, version)
        if not package_info:
            return False
        
        # Extract dependencies
        deps = extract_dependencies(package_info)
        
        # Store requirements
        for dep in deps:
            if dep.name not in self.all_requirements:
                self.all_requirements[dep.name] = []
            self.all_requirements[dep.name].append(dep)
        
        # Recursively resolve dependencies
        for dep in deps:
            # For transitive deps, we don't specify version (use latest compatible)
            self.resolve(dep.name, None, depth + 1)
        
        return True
    
    def check_conflicts(self, existing_reqs: List[Requirement]) -> List[ConflictInfo]:
        """Check for conflicts between existing and resolved requirements."""
        conflicts = []
        
        # Build map of existing requirements
        existing_map: Dict[str, List[Requirement]] = {}
        for req in existing_reqs:
            if req.name not in existing_map:
                existing_map[req.name] = []
            existing_map[req.name].append(req)
        
        # Check each package
        all_packages = set(existing_map.keys()) | set(self.all_requirements.keys())
        
        for package in sorted(all_packages):
            existing = existing_map.get(package, [])
            new = self.all_requirements.get(package, [])
            
            # Collect all constraints
            all_constraints = existing + new
            
            if not existing and new:
                # New dependency
                conflicts.append(ConflictInfo(
                    package=package,
                    existing_constraints=[],
                    new_constraints=[str(r) for r in new],
                    compatible=True,
                    is_new=True
                ))
            elif existing and not new:
                # Existing dependency, no new constraint
                continue
            else:
                # Check compatibility
                compatible = self._check_constraint_compatibility(all_constraints)
                conflicts.append(ConflictInfo(
                    package=package,
                    existing_constraints=[str(r) for r in existing],
                    new_constraints=[str(r) for r in new],
                    compatible=compatible,
                    is_new=False
                ))
        
        return conflicts
    
    def _check_constraint_compatibility(self, requirements: List[Requirement]) -> bool:
        """Check if a set of requirements can be satisfied by any version."""
        # Collect all constraints
        all_constraints = []
        for req in requirements:
            all_constraints.extend(req.constraints)
        
        if not all_constraints:
            return True
        
        # Check for obvious incompatibilities
        # Collect all ==, !=, >=, >, <=, < constraints
        exact_versions = []
        excluded_versions = set()
        min_version = None
        max_version = None
        
        for constraint in all_constraints:
            if constraint.operator == '==':
                exact_versions.append(constraint.version)
            elif constraint.operator == '!=':
                excluded_versions.add(constraint.version)
            elif constraint.operator == '>=' or constraint.operator == '>':
                if min_version is None or constraint.version > min_version:
                    min_version = constraint.version
            elif constraint.operator == '<=' or constraint.operator == '<':
                if max_version is None or constraint.version < max_version:
                    max_version = constraint.version
            elif constraint.operator == '~=':
                # Compatible release ~=X.Y.Z means >=X.Y.Z,<X.(Y+1).0
                if min_version is None or constraint.version > min_version:
                    min_version = constraint.version
                if len(constraint.version.release) >= 2:
                    limit = constraint.version.release[:-1] + (constraint.version.release[-2] + 1,)
                    limit_version = Version(release=limit)
                    if max_version is None or limit_version < max_version:
                        max_version = limit_version
        
        # If there are exact version requirements, check if they're all the same
        if exact_versions:
            if len(set(exact_versions)) > 1:
                return False  # Multiple different exact versions required
            exact = exact_versions[0]
            # Check if exact version satisfies all other constraints
            return all(c.check(exact) for c in all_constraints)
        
        # Check if min_version and max_version are compatible
        if min_version and max_version:
            if min_version >= max_version:
                return False
        
        # Check if there are any excluded versions that would block everything
        # For simplicity, we'll assume compatible if we get here
        # A more sophisticated implementation would do proper range intersection
        
        # Generate test versions to verify
        test_versions = []
        if min_version:
            test_versions.append(min_version)
        if max_version:
            test_versions.append(max_version)
        
        # Add some intermediate versions
        if min_version and max_version:
            # Try a version in between
            if len(min_version.release) >= 2:
                mid_release = min_version.release[:-1] + (min_version.release[-1] + 1,)
                test_versions.append(Version(release=mid_release))
        elif min_version:
            # Try incrementing the last component
            if len(min_version.release) >= 1:
                new_release = min_version.release[:-1] + (min_version.release[-1] + 1,)
                test_versions.append(Version(release=new_release))
        
        # Check if any test version satisfies all constraints
        for version in test_versions:
            if all(c.check(version) for c in all_constraints):
                return True
        
        # If we have no test versions but no obvious conflicts, assume compatible
        if not test_versions and not exact_versions:
            return True
        
        return False


def format_text_output(conflicts: List[ConflictInfo], package_name: str, quiet: bool = False) -> str:
    """Format output as human-readable text."""
    lines = []
    
    has_conflicts = any(not c.compatible and not c.is_new for c in conflicts)
    compatible_count = sum(1 for c in conflicts if c.compatible and not c.is_new)
    new_count = sum(1 for c in conflicts if c.is_new)
    conflict_count = sum(1 for c in conflicts if not c.compatible and not c.is_new)
    
    if not quiet:
        lines.append("")
    
    for conflict in conflicts:
        if conflict.is_new:
            if not quiet:
                lines.append(f"✓ {conflict.package}: no conflict (new dependency)")
        elif conflict.compatible:
            if not quiet:
                lines.append(f"✓ {conflict.package}: compatible")
        else:
            lines.append(f"⚠ CONFLICT FOUND:")
            lines.append(f"  {conflict.package}:")
            if conflict.existing_constraints:
                lines.append(f"    existing: {', '.join(conflict.existing_constraints)}")
            if conflict.new_constraints:
                lines.append(f"    {package_name} requires: {', '.join(conflict.new_constraints)}")
            lines.append(f"    These constraints are incompatible!")
            lines.append("")
    
    if not quiet:
        lines.append("")
        lines.append(f"Result: {conflict_count} conflict(s), {compatible_count} compatible, {new_count} new")
    
    return "\n".join(lines)


def format_json_output(conflicts: List[ConflictInfo]) -> str:
    """Format output as JSON."""
    result = {
        "conflicts": [],
        "compatible": [],
        "new": [],
        "summary": {
            "total_conflicts": 0,
            "total_compatible": 0,
            "total_new": 0
        }
    }
    
    for conflict in conflicts:
        item = {
            "package": conflict.package,
            "existing_constraints": conflict.existing_constraints,
            "new_constraints": conflict.new_constraints
        }
        
        if conflict.is_new:
            result["new"].append(item)
            result["summary"]["total_new"] += 1
        elif conflict.compatible:
            result["compatible"].append(item)
            result["summary"]["total_compatible"] += 1
        else:
            result["conflicts"].append(item)
            result["summary"]["total_conflicts"] += 1
    
    return json.dumps(result, indent=2)


def main():
    parser = argparse.ArgumentParser(
        description="Pre-install dependency conflict predictor for Python packages.",
        formatter_class=argparse.RawDescriptionHelpFormatter
    )
    
    parser.add_argument(
        "package",
        help="Package to check (format: PACKAGE or PACKAGE==VERSION)"
    )
    parser.add_argument(
        "-r", "--requirements",
        default="requirements.txt",
        help="Requirements file (default: requirements.txt)"
    )
    parser.add_argument(
        "--depth",
        type=int,
        default=3,
        help="Transitive dependency depth (default: 3)"
    )
    parser.add_argument(
        "--format",
        choices=["text", "json"],
        default="text",
        help="Output format (default: text)"
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Exit 1 if conflicts found (CI mode)"
    )
    parser.add_argument(
        "--show-tree",
        action="store_true",
        help="Show full dependency tree"
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=10,
        help="HTTP timeout in seconds (default: 10)"
    )
    parser.add_argument(
        "-q", "--quiet",
        action="store_true",
        help="Only show conflicts"
    )
    
    args = parser.parse_args()
    
    # Parse package name and version
    package_name = args.package
    package_version = None
    
    if "==" in package_name:
        package_name, package_version = package_name.split("==", 1)
    
    # Parse existing requirements
    existing_reqs = []
    if args.requirements.endswith('.toml'):
        existing_reqs = parse_pyproject_toml(args.requirements)
    else:
        existing_reqs = parse_requirements_txt(args.requirements)
    
    if not args.quiet:
        print(f"Checking: {package_name}{f'=={package_version}' if package_version else ''} against {args.requirements} ({len(existing_reqs)} packages)")
        print(f"\nFetching {package_name}{f'=={package_version}' if package_version else ''} dependencies from PyPI...")
    
    # Initialize PyPI cache and resolver
    pypi_cache = PyPICache(timeout=args.timeout)
    resolver = DependencyResolver(pypi_cache, max_depth=args.depth)
    
    # Resolve dependencies
    try:
        success = resolver.resolve(package_name, package_version)
        if not success:
            print(f"Error: Package {package_name}{f'=={package_version}' if package_version else ''} not found on PyPI", file=sys.stderr)
            sys.exit(1)
    except Exception as e:
        print(f"Error fetching dependencies: {e}", file=sys.stderr)
        sys.exit(1)
    
    # Show immediate dependencies
    if not args.quiet and package_name in resolver.all_requirements:
        print(f"  {package_name}{f'=={package_version}' if package_version else ''} requires:")
        for req in resolver.all_requirements.get(package_name, []):
            print(f"    {req}")
    
    if not args.quiet:
        print(f"\nResolving transitive dependencies (depth {args.depth})...")
    
    # Check for conflicts
    conflicts = resolver.check_conflicts(existing_reqs)
    
    # Format output
    if args.format == "json":
        print(format_json_output(conflicts))
    else:
        print(format_text_output(conflicts, package_name, args.quiet))
    
    # Exit with error code if conflicts found and --check is set
    has_conflicts = any(not c.compatible and not c.is_new for c in conflicts)
    if args.check and has_conflicts:
        sys.exit(1)


if __name__ == "__main__":
    main()
