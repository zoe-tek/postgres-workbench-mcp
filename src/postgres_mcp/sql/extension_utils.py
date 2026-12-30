"""Utilities for working with PostgreSQL extensions."""

import logging
from dataclasses import dataclass
from typing import Literal

from .safe_sql import SafeSqlDriver
from .sql_driver import SqlDriver

logger = logging.getLogger(__name__)

# Single global PostgreSQL version cache
# TODO: If we support multiple connections in the future, this should be connection-specific
_POSTGRES_VERSION = None


@dataclass
class ExtensionStatus:
    """Status of an extension."""

    is_installed: bool
    is_available: bool
    name: str
    message: str
    default_version: str | None


def reset_postgres_version_cache() -> None:
    """Reset the PostgreSQL version cache. Primarily used for testing."""
    global _POSTGRES_VERSION
    _POSTGRES_VERSION = None


async def get_postgres_version(sql_driver: SqlDriver) -> int:
    """
    Get the major PostgreSQL version as an integer.

    Args:
        sql_driver: An instance of SqlDriver to execute queries

    Returns:
        The major PostgreSQL version as an integer (e.g., 16 for PostgreSQL 16.2)
        Returns 0 if the version cannot be determined
    """
    # Check if we have a cached version
    global _POSTGRES_VERSION
    if _POSTGRES_VERSION is not None:
        return _POSTGRES_VERSION

    try:
        rows = await sql_driver.execute_query("SHOW server_version")
        if not rows:
            logger.warning("Could not determine PostgreSQL version")
            return 0

        version_string = rows[0].cells["server_version"]
        # Extract the major version (before the first dot)
        major_version = version_string.split(".")[0]
        version = int(major_version)

        # Cache the version globally
        _POSTGRES_VERSION = version

        return version
    except Exception as e:
        raise ValueError("Error determining PostgreSQL version") from e


async def check_postgres_version_requirement(sql_driver: SqlDriver, min_version: int, feature_name: str) -> tuple[bool, str]:
    """
    Check if the PostgreSQL version meets the minimum requirement.

    Args:
        sql_driver: An instance of SqlDriver to execute queries
        min_version: The minimum required PostgreSQL version
        feature_name: Name of the feature that requires this version

    Returns:
        A tuple of (meets_requirement, message)
    """
    pg_version = await get_postgres_version(sql_driver)

    if pg_version >= min_version:
        return True, f"PostgreSQL version {pg_version} meets the requirement for {feature_name}"

    return False, (
        f"This feature ({feature_name}) requires PostgreSQL {min_version} or later. Your current version is PostgreSQL {pg_version or 'unknown'}."
    )


async def check_extension(
    sql_driver: SqlDriver,
    extension_name: str,
    include_messages: bool = True,
    message_type: Literal["plain", "markdown"] = "plain",
) -> ExtensionStatus:
    """
    Check if a PostgreSQL extension is installed or available.

    Args:
        sql_driver: An instance of SqlDriver to execute queries
        extension_name: Name of the extension to check
        include_messages: Whether to include user-friendly messages in the result
        message_type: Format for messages - 'plain' or 'markdown'

    Returns:
        ExtensionStatus with fields:
            - is_installed: True if the extension is installed
            - is_available: True if installed or available on the server
            - name: The extension name
            - message: A user-friendly message about the extension status
            - default_version: The default version of the extension if available
    """
    # Check if the extension is installed
    installed_result = await SafeSqlDriver.execute_param_query(
        sql_driver,
        "SELECT extversion FROM pg_extension WHERE extname = {}",
        [extension_name],
    )

    # Initialize result
    result = ExtensionStatus(
        is_installed=False,
        is_available=False,
        name=extension_name,
        message="",
        default_version=None,
    )

    if installed_result and len(installed_result) > 0:
        # Extension is installed
        version = installed_result[0].cells.get("extversion", "unknown")
        result.is_installed = True
        result.is_available = True

        if include_messages:
            if message_type == "markdown":
                result.message = f"The **{extension_name}** extension (version {version}) is already installed."
            else:
                result.message = f"The {extension_name} extension (version {version}) is already installed."
    else:
        # Check if the extension is available but not installed
        available_result = await SafeSqlDriver.execute_param_query(
            sql_driver,
            "SELECT default_version FROM pg_available_extensions WHERE name = {}",
            [extension_name],
        )

        if available_result and len(available_result) > 0:
            # Extension is available but not installed
            result.is_available = True
            result.default_version = available_result[0].cells.get("default_version")

        if include_messages:
            result.message = missing_extension_message(result, message_type)

    return result


def missing_extension_message(status: ExtensionStatus, message_type: Literal["plain", "markdown"] = "plain") -> str:
    name = f"**{status.name}**" if message_type == "markdown" else status.name
    if status.is_available:
        return (
            f"The {name} extension is available on this server but is not currently installed in this database. "
            "Ask a database administrator to enable it here."
        )
    return (
        f"The {name} extension is not available on this PostgreSQL server. "
        "Ask a database administrator to check server support before enabling it in this database."
    )


async def check_hypopg_installation_status(sql_driver: SqlDriver, message_type: Literal["plain", "markdown"] = "markdown") -> tuple[bool, str]:
    """
    Get a detailed status message for the HypoPG extension.

    Args:
        sql_driver: An instance of SqlDriver to execute queries
        message_type: Format for messages - 'plain' or 'markdown'

    Returns:
        Whether HypoPG is installed and a formatted status message.
    """
    status = await check_extension(sql_driver, "hypopg", message_type=message_type)
    if status.is_installed:
        return True, status.message
    return False, f"Hypothetical index analysis requires HypoPG. {status.message} You can still run EXPLAIN without hypothetical indexes."
