# Copyright 2026 The ros2ci authors
# SPDX-License-Identifier: Apache-2.0

"""What a package.xml says, in the terms Debian packaging needs."""

import os
import re

from catkin_pkg.package import parse_package

# The build types there is a debian/rules for.
SUPPORTED_BUILD_TYPES = ('ament_cmake', 'ament_python', 'cmake')

# Every ROS 2 package depends on ros_workspace, which sets up the
# environment under /opt/ros. These are the packages ros_workspace itself
# is built from, which cannot depend on it. bloom has the same rule.
WITHOUT_ROS_WORKSPACE = ('ament_cmake_core', 'ament_package', 'ros_workspace')

# package.xml version attributes, as Debian relations.
RELATIONS = (
    ('version_lt', '<<'),
    ('version_lte', '<='),
    ('version_eq', '='),
    ('version_gte', '>='),
    ('version_gt', '>>'),
)


class PackagingError(Exception):
    """The package cannot be packaged as it stands."""


class UnresolvedKeys(PackagingError):
    """Some rosdep keys have no Debian package on this platform."""

    def __init__(self, problems):
        self.problems = problems
        super().__init__('; '.join('%s: %s' % item for item in problems))


class Dependency:
    """One rosdep key, with the version limits package.xml put on it."""

    def __init__(self, key, relations=()):
        self.key = key
        self.relations = tuple(relations)

    @classmethod
    def from_xml(cls, dependency):
        relations = []
        for attribute, relation in RELATIONS:
            version = getattr(dependency, attribute, None)
            if version is not None:
                relations.append((relation, version))
        return cls(dependency.name, relations)


def conditions(rosdistro):
    """
    What the conditions in a package.xml are decided with.

    Groups are resolved, so ``DISABLE_GROUPS_WORKAROUND`` is set: a
    package does not also get the dependencies its manifest lists for
    tools that cannot resolve a group.
    """
    return {
        'ROS_VERSION': '2',
        'ROS_DISTRO': rosdistro,
        'ROS_PYTHON_VERSION': '3',
        'DISABLE_GROUPS_WORKAROUND': '1',
    }


class Alternatives:
    """Several rosdep keys of which one is enough, the first preferred."""

    relations = ()

    def __init__(self, keys):
        self.keys = tuple(keys)
        self.key = ' | '.join(self.keys)


_NAME = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_-]*$')


def one_of_groups(settings):
    """
    Which groups need only one member where the package runs, from words
    of the form ``group=member``: a dict of the group to the member that
    is preferred.
    """
    one_of = {}
    for setting in settings:
        group, equals, member = setting.partition('=')
        if not equals or not _NAME.match(group) or not _NAME.match(member):
            raise PackagingError('%r does not say which group needs only one member and which member is '
                                 'preferred, as group=member' % (setting,))
        one_of[group] = member
    return one_of


def load(package_dir, rosdistro, released=None):
    """
    Read package.xml, with its conditions decided for a ROS 2 distribution
    and the groups it depends on resolved.

    ``released`` returns the packages of the distribution, as catkin_pkg
    parsed them and with the conditions on their group memberships
    decided. It is called only if the package depends on a group. A
    group's members are the packages of the distribution that say they
    are in it, so what a package gets depends on what is released.
    """
    package = parse_package(os.path.join(package_dir, 'package.xml'))
    package.evaluate_conditions(conditions(rosdistro))
    groups = [group for group in package.group_depends if group.evaluated_condition is not False]
    if groups:
        if released is None:
            raise PackagingError(
                'the package depends on the group %s, and the packages of the distribution are not known'
                % groups[0].name)
        try:
            packages = released()
        except Exception as e:  # whatever reading a rosdistro can raise
            raise PackagingError('the packages of the distribution cannot be read, to find the members of '
                                 'the group %s: %s' % (groups[0].name, e))
        for group in groups:
            group.extract_group_members(packages)
    return package


def _group_members(package, one_of=None):
    """
    The other packages in the groups the package depends on.

    ``one_of`` names groups of which one member is enough, each with the
    member that is preferred: such a group gives one dependency that any
    of its members meets, the preferred one first.
    """
    one_of = one_of or {}
    groups = [group for group in package.group_depends if group.evaluated_condition is not False]
    for name in sorted(set(one_of) - {group.name for group in groups}):
        raise PackagingError('one member of the group %s was said to be enough, and the package does not '
                             'depend on that group' % name)
    every, alternatives = set(), []
    for group in groups:
        members = sorted(set(group.members) - {package.name})
        if group.name not in one_of:
            every.update(members)
        elif members:
            preferred = one_of[group.name]
            alternatives.append(Alternatives(
                [member for member in members if member == preferred]
                + [member for member in members if member != preferred]))
    return [Dependency(name) for name in sorted(every)] + alternatives


def _active(dependencies):
    return [Dependency.from_xml(d) for d in dependencies if d.evaluated_condition is not False]


def _with_ros_workspace(package, dependencies):
    if package.name not in WITHOUT_ROS_WORKSPACE:
        dependencies.append(Dependency('ros_workspace'))
    return dependencies


def build_dependencies(package):
    """What has to be installed to build the package."""
    return _with_ros_workspace(
        package, _active(package.build_depends + package.buildtool_depends) + _group_members(package))


def test_dependencies(package):
    """What has to be installed as well to run its tests."""
    return _active(package.test_depends)


def run_dependencies(package, one_of=None):
    """
    What has to be installed wherever the built package is. ``one_of``
    names the groups of which one member is enough there; see
    ``one_of_groups``.
    """
    return _with_ros_workspace(
        package,
        _active(package.run_depends + package.buildtool_export_depends) + _group_members(package, one_of))


def conflicts(package):
    return _active(package.conflicts)


def replaces(package):
    return _active(package.replaces)


def debian_name(name, rosdistro):
    """The Debian package a ROS package becomes."""
    return 'ros-%s-%s' % (rosdistro, name.replace('_', '-'))


def relations(dependencies, resolver):
    """
    Turn rosdep keys into the entries of a Debian relationship field.

    ``resolver`` takes a key and returns the names of the Debian packages
    that provide it, or raises ``KeyError`` or ``LookupError`` with the
    reason it cannot. Every key is tried before anything is reported, so
    that one run names all the keys that are missing.
    """
    entries = set()
    problems = []
    for dependency in dependencies:
        if isinstance(dependency, Alternatives):
            resolved = []
            for key in dependency.keys:
                try:
                    names = resolver(key)
                except LookupError as e:
                    problems.append((key, str(e).strip('\'"') or 'no rule'))
                    continue
                if len(names) != 1:
                    problems.append((key, 'it is %d packages, and cannot be one of several that would do'
                                     % len(names)))
                    continue
                resolved.append(names[0])
            if len(resolved) == len(dependency.keys):
                entries.add(' | '.join(resolved))
            continue
        try:
            names = resolver(dependency.key)
        except LookupError as e:
            problems.append((dependency.key, str(e).strip('\'"') or 'no rule'))
            continue
        for name in names:
            if dependency.relations:
                for relation, version in dependency.relations:
                    entries.add('%s (%s %s)' % (name, relation, version))
            else:
                entries.add(name)
    if problems:
        raise UnresolvedKeys(problems)
    return sorted(entries)
