"""Auto-generated click CLI mirroring the MCP server's tool surface.

Every ``@mcp.tool`` registered by ``ms365_mcp.tools.register_all`` becomes a
click subcommand under a group named after its source module. Flags are
generated from each tool's JSON Schema — strings/ints/bools/enums map to
native click options; recipient arrays, ``EmailAddress`` envelopes, and
``DateTimeTimeZone`` blocks get bespoke adapters; everything else falls
back to ``--<field>-json '...'`` escape hatches.

Both surfaces dispatch through ``FastMCP.call_tool`` so input validation
and business logic stay byte-identical between CLI and MCP.
"""

from __future__ import annotations

import asyncio
import json
import re
import sys
from typing import TYPE_CHECKING, Any

import click
from click.core import ParameterSource

if TYPE_CHECKING:
    from collections.abc import Callable

    from fastmcp import FastMCP
    from fastmcp.tools.function_tool import FunctionTool

# ---------------------------------------------------------------------------
# Lazy server bootstrap — built on first command execution, not on import.
# ---------------------------------------------------------------------------

_app_singleton: FastMCP | None = None


def _get_app() -> FastMCP:
    """Build (or return cached) FastMCP instance with all tools registered.

    Imports ServerContext + GraphClient and installs them as the global
    context the tool modules read. Idempotent — first call wins.
    """
    global _app_singleton  # ruff: ignore[global-statement] — intentional module-level singleton
    if _app_singleton is not None:
        return _app_singleton

    from fastmcp import FastMCP

    from ._context import ServerContext, get_context, set_context
    from .auth import TokenProvider
    from .config import load_settings
    from .graph import GraphClient
    from .tools import register_all

    try:
        get_context()
    except RuntimeError:
        settings = load_settings()
        provider = TokenProvider(settings)
        graph = GraphClient(provider)
        set_context(ServerContext(settings=settings, graph=graph))

    app: FastMCP = FastMCP(name="ms365-cli")
    register_all(app)
    _app_singleton = app
    return app


# ---------------------------------------------------------------------------
# Schema helpers.
# ---------------------------------------------------------------------------


def _unwrap_optional(schema: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    """Strip ``anyOf [T, null]`` Optional wrapping. Returns (inner, is_optional)."""
    if "anyOf" in schema:
        branches = schema["anyOf"]
        non_null = [b for b in branches if b.get("type") != "null"]
        if len(non_null) == 1 and len(branches) == 2:
            merged = dict(non_null[0])
            # Preserve top-level metadata (default, description) from the wrapper.
            for k in ("default", "description"):
                if k in schema and k not in merged:
                    merged[k] = schema[k]
            return merged, True
    return schema, False


def _is_recipient_object(schema: dict[str, Any]) -> bool:
    """Detect the ``Recipient`` shape: ``{emailAddress: {address, name?}}``."""
    if schema.get("type") != "object":
        return False
    props = schema.get("properties", {})
    if set(props.keys()) != {"emailAddress"}:
        return False
    ea = props["emailAddress"]
    if ea.get("type") != "object":
        return False
    ea_props = ea.get("properties", {})
    return "address" in ea_props


def _is_email_address_object(schema: dict[str, Any]) -> bool:
    """Detect a bare ``EmailAddress`` shape: ``{address, name?}``."""
    if schema.get("type") != "object":
        return False
    props = schema.get("properties", {})
    return "address" in props and set(props.keys()) <= {"address", "name"}


def _is_datetime_tz_object(schema: dict[str, Any]) -> bool:
    """Detect the ``DateTimeTimeZone`` shape: ``{dateTime, timeZone}``."""
    if schema.get("type") != "object":
        return False
    props = schema.get("properties", {})
    return "dateTime" in props and "timeZone" in props


def _is_item_body_object(schema: dict[str, Any]) -> bool:
    """Detect the ``ItemBody`` shape: ``{content, contentType}``."""
    if schema.get("type") != "object":
        return False
    props = schema.get("properties", {})
    return "content" in props and "contentType" in props


_RECIPIENT_RE = re.compile(r"^\s*(?:(?P<name>[^<>]+?)\s*<)?(?P<email>[^<>\s@]+@[^<>\s@]+)>?\s*$")


def _parse_recipient(raw: str) -> dict[str, Any]:
    """Parse ``email`` or ``"Display Name <email>"`` into a Recipient object."""
    match = _RECIPIENT_RE.match(raw)
    if not match:
        msg = f"Invalid recipient {raw!r}: expected 'email' or 'Name <email>'"
        raise click.BadParameter(msg)
    name = match.group("name")
    email = match.group("email")
    inner: dict[str, Any] = {"address": email}
    if name:
        inner["name"] = name.strip()
    return {"emailAddress": inner}


def _parse_email_address(raw: str) -> dict[str, Any]:
    """Parse ``email`` or ``"Name <email>"`` into a bare EmailAddress object."""
    return _parse_recipient(raw)["emailAddress"]


def _kebab(name: str) -> str:
    """Snake / camel to kebab. Used for flag names."""
    s = re.sub(r"([a-z0-9])([A-Z])", r"\1-\2", name)
    return s.replace("_", "-").lower()


def _json_callback(_ctx: click.Context, _param: click.Parameter, value: str | None) -> Any:
    """Click callback that parses a JSON-string option into a Python object."""
    if value is None:
        return None
    try:
        return json.loads(value)
    except json.JSONDecodeError as exc:
        msg = f"invalid JSON: {exc}"
        raise click.BadParameter(msg) from exc


def _string_list_json_callback(ctx: click.Context, param: click.Parameter, value: str | None) -> list[str] | None:
    """Parse and validate an explicit JSON string array."""
    parsed = _json_callback(ctx, param, value)
    if parsed is None:
        return None
    if not isinstance(parsed, list) or not all(isinstance(item, str) for item in parsed):
        raise click.BadParameter("expected a JSON array of strings")
    return parsed


# ---------------------------------------------------------------------------
# Per-property option synthesis.
# ---------------------------------------------------------------------------


def _options_for_property(prop_name: str, raw_schema: dict[str, Any], required: bool) -> list[click.Option]:
    """Build one or more click options for a single schema property.

    Returns a list because some schema shapes expand to multiple flags
    (e.g. DateTimeTimeZone → ``--start`` + ``--start-tz``).
    """
    schema, was_optional = _unwrap_optional(raw_schema)
    is_required = required and not was_optional and "default" not in schema
    default = schema.get("default")
    description = schema.get("description") or raw_schema.get("description") or ""
    base_flag = f"--{_kebab(prop_name)}"

    # 1. Array of Recipient → repeatable --to a@b --to c@d
    if schema.get("type") == "array":
        item = schema.get("items", {})
        item_inner, _ = _unwrap_optional(item)
        if _is_recipient_object(item_inner):
            return [_make_recipient_list_option(prop_name, base_flag, description, is_required)]
        if item_inner.get("type") == "string":
            options = [_make_string_list_option(prop_name, base_flag, description, default, is_required)]
            if prop_name == "categories":
                options.append(_make_string_list_json_option(prop_name, base_flag, description))
            return options
        # Array of unknown objects — JSON escape hatch.
        return [_make_json_option(prop_name, base_flag, description, default, is_required)]

    # 2. Single Recipient / EmailAddress / DateTimeTimeZone / ItemBody adapters
    if schema.get("type") == "object":
        if _is_recipient_object(schema):
            return [_make_recipient_option(prop_name, base_flag, description, default, is_required)]
        if _is_email_address_object(schema):
            return [_make_email_address_option(prop_name, base_flag, description, default, is_required)]
        if _is_datetime_tz_object(schema):
            if prop_name in {"start", "end"}:
                description = raw_schema.get("description") or description
            return _make_datetime_tz_options(prop_name, base_flag, description, default, is_required)
        if _is_item_body_object(schema):
            return _make_item_body_options(prop_name, base_flag, description, default, is_required)
        return [_make_json_option(prop_name, base_flag, description, default, is_required)]

    # 3. Enum (string with enum members)
    if "enum" in schema:
        return [
            click.Option(
                [base_flag, prop_name],
                type=click.Choice(schema["enum"]),
                required=is_required,
                default=default,
                show_default=default is not None,
                help=description or None,
            ),
        ]

    # 4. Primitives
    stype = schema.get("type")
    options: list[click.Option]
    if stype == "boolean":
        options = [_make_bool_option(prop_name, base_flag, description, default, is_required)]
    elif stype == "integer":
        options = [_make_int_option(prop_name, base_flag, description, schema, default, is_required)]
    elif stype == "string":
        options = [_make_string_option(prop_name, base_flag, description, default, is_required)]
    else:
        # 5. Fallback for genuine unions or unknown shapes
        return [_make_json_option(prop_name, base_flag, description, default, is_required)]

    if was_optional and default is not None:
        options.append(_make_null_option(prop_name, base_flag))
    return options


def _make_string_option(prop: str, flag: str, help_: str, default: Any, required: bool) -> click.Option:
    return click.Option(
        [flag, prop],
        type=str,
        required=required,
        default=default,
        show_default=default is not None,
        help=help_ or None,
    )


def _make_null_option(prop: str, flag: str) -> click.Option:
    """Expose explicit null separately from omission when a nullable property has a non-null default."""
    return click.Option(
        [f"{flag}-null", f"_{prop}_is_null"],
        is_flag=True,
        default=False,
        help=f"Pass explicit null for {prop}, overriding its default.",
    )


def _make_int_option(
    prop: str, flag: str, help_: str, schema: dict[str, Any], default: Any, required: bool
) -> click.Option:
    minimum = schema.get("minimum")
    maximum = schema.get("maximum")
    int_type: type | click.IntRange = int
    if minimum is not None or maximum is not None:
        int_type = click.IntRange(min=minimum, max=maximum)
    return click.Option(
        [flag, prop],
        type=int_type,
        required=required,
        default=default,
        show_default=default is not None,
        help=help_ or None,
    )


def _make_bool_option(prop: str, flag: str, help_: str, default: Any, required: bool) -> click.Option:
    # Boolean flag with --foo / --no-foo per click convention. The paired form
    # produces a true tri-state when default=None: omitted -> None, --foo -> True,
    # --no-foo -> False. Required bools collapse to a strict pair with no default.
    kebab = flag.lstrip("-")
    return click.Option(
        [f"--{kebab}/--no-{kebab}", prop],
        required=required,
        default=default,
        show_default=default is not None,
        help=help_ or None,
    )


def _make_string_list_option(prop: str, flag: str, help_: str, default: Any, required: bool) -> click.Option:
    return click.Option(
        [flag, prop],
        type=str,
        multiple=True,
        required=required,
        default=default or (),
        help=(help_ or "") + " (repeatable)",
    )


def _make_string_list_json_option(prop: str, flag: str, help_: str) -> click.Option:
    """Provide an explicit JSON form when an empty string list is meaningful."""
    return click.Option(
        [f"{flag}-json", f"_{prop}_json"],
        type=str,
        required=False,
        default=None,
        callback=_string_list_json_callback,
        help=(help_ or "") + " (JSON array; use [] to clear)",
    )


def _make_json_option(prop: str, flag: str, help_: str, default: Any, required: bool) -> click.Option:
    """JSON escape hatch for nested objects / unions we don't have a custom adapter for."""
    suffix = "-json"
    full = f"{flag}{suffix}"
    hint = " (JSON object)" if not help_.endswith(")") else ""
    return click.Option(
        [full, prop],
        type=str,
        required=required,
        default=json.dumps(default) if default is not None else None,
        callback=_json_callback,
        help=(help_ or "") + hint,
    )


def _recipient_callback(
    _ctx: click.Context, _param: click.Parameter, value: tuple[str, ...]
) -> list[dict[str, Any]] | None:
    if not value:
        return None
    return [_parse_recipient(v) for v in value]


def _make_recipient_list_option(prop: str, flag: str, help_: str, required: bool) -> click.Option:
    return click.Option(
        [flag, prop],
        type=str,
        multiple=True,
        required=required,
        callback=_recipient_callback,
        help=(help_ or "") + " — repeatable, accepts 'email' or 'Name <email>'",
    )


def _single_recipient_callback(
    _ctx: click.Context, _param: click.Parameter, value: str | None
) -> dict[str, Any] | None:
    if value is None:
        return None
    return _parse_recipient(value)


def _make_recipient_option(prop: str, flag: str, help_: str, default: Any, required: bool) -> click.Option:
    return click.Option(
        [flag, prop],
        type=str,
        required=required,
        default=default,
        callback=_single_recipient_callback,
        help=(help_ or "") + " — 'email' or 'Name <email>'",
    )


def _single_email_callback(_ctx: click.Context, _param: click.Parameter, value: str | None) -> dict[str, Any] | None:
    if value is None:
        return None
    return _parse_email_address(value)


def _make_email_address_option(prop: str, flag: str, help_: str, default: Any, required: bool) -> click.Option:
    return click.Option(
        [flag, prop],
        type=str,
        required=required,
        default=default,
        callback=_single_email_callback,
        help=(help_ or "") + " — 'email' or 'Name <email>'",
    )


def _make_datetime_tz_options(prop: str, flag: str, help_: str, default: Any, required: bool) -> list[click.Option]:
    """Expand a DateTimeTimeZone block into two flags: --<prop> ISO + --<prop>-tz IANA."""
    tz_flag = f"{flag}-tz"
    event_time = prop in {"start", "end"}
    tz_default = (default or {}).get("timeZone", "UTC") if isinstance(default, dict) else "UTC"
    return [
        click.Option(
            [flag, f"_{prop}_iso"],
            type=str,
            required=required,
            default=(default or {}).get("dateTime") if isinstance(default, dict) else None,
            help=help_ if event_time else (help_ or "") + " — ISO 8601, e.g. 2026-05-20T15:00:00",
        ),
        click.Option(
            [tz_flag, f"_{prop}_tz"],
            type=str,
            required=False,
            default=None if event_time else tz_default,
            show_default=not event_time,
            help=(
                "Time zone (e.g. America/Los_Angeles). Defaults to UTC; shared with --is-all-day."
                if event_time
                else f"IANA timezone for {prop} (e.g. America/Los_Angeles)."
            ),
        ),
    ]


def _make_item_body_options(prop: str, flag: str, help_: str, default: Any, required: bool) -> list[click.Option]:
    """Expand an ItemBody block into --<prop> TEXT + --<prop>-html flag."""
    html_flag = f"{flag}-html"
    default_content = (default or {}).get("content") if isinstance(default, dict) else None
    default_is_html = (default or {}).get("contentType") == "html" if isinstance(default, dict) else False
    return [
        click.Option(
            [flag, f"_{prop}_content"],
            type=str,
            required=required,
            default=default_content,
            help=help_ or None,
        ),
        click.Option(
            [f"{html_flag}/--{_kebab(prop)}-text", f"_{prop}_is_html"],
            is_flag=True,
            default=default_is_html,
            help=f"Mark --{_kebab(prop)} as text/html instead of plain text.",
        ),
    ]


# ---------------------------------------------------------------------------
# Argument reassembly: click kwargs → MCP-tool input dict.
# ---------------------------------------------------------------------------


def _reassemble_args(
    properties: dict[str, dict[str, Any]],
    kwargs: dict[str, Any],
    *,
    explicit_properties: set[str] | None = None,
) -> dict[str, Any]:
    """Convert click's flat kwargs back into the dict the MCP tool expects.

    Strips omitted ``None`` values so pydantic defaults apply; preserves null
    selected through a generated ``--<property>-null`` flag; and folds split
    DateTimeTimeZone / ItemBody flags back into nested objects.
    """
    explicit_properties = explicit_properties or set()
    out: dict[str, Any] = {}
    for prop, raw_schema in properties.items():
        schema, _ = _unwrap_optional(raw_schema)
        if kwargs.get(f"_{prop}_is_null"):
            if prop in explicit_properties:
                raise click.UsageError(f"--{_kebab(prop)} and --{_kebab(prop)}-null are mutually exclusive")
            out[prop] = None
            continue
        explicit_list = kwargs.get(f"_{prop}_json")
        if explicit_list is not None:
            if kwargs.get(prop):
                raise click.UsageError(f"--{_kebab(prop)} and --{_kebab(prop)}-json are mutually exclusive")
            out[prop] = explicit_list
            continue
        # DateTimeTimeZone reassembly
        if schema.get("type") == "object" and _is_datetime_tz_object(schema):
            iso = kwargs.get(f"_{prop}_iso")
            tz = kwargs.get(f"_{prop}_tz")
            if kwargs.get("is_all_day") and prop in {"start", "end"}:
                if iso is None and tz is not None:
                    raise click.UsageError(f"--{prop}-tz requires --{prop}.")
                if tz is None:
                    tz = kwargs.get("_start_tz" if prop == "end" else "_end_tz")
                if tz is not None and not tz.strip():
                    raise click.UsageError(
                        "All-day events require the same time zone for both dates; omit blank zones."
                    )
            if iso is not None:
                out[prop] = {"dateTime": iso, "timeZone": tz or "UTC"}
            continue
        # ItemBody reassembly
        if schema.get("type") == "object" and _is_item_body_object(schema):
            content = kwargs.get(f"_{prop}_content")
            is_html = kwargs.get(f"_{prop}_is_html", False)
            if content is not None:
                out[prop] = {"content": content, "contentType": "html" if is_html else "text"}
            continue
        # Everything else passes through under its real name
        value = kwargs.get(prop)
        if value is None or value == ():
            continue
        out[prop] = value
    return out


# ---------------------------------------------------------------------------
# Command synthesis.
# ---------------------------------------------------------------------------


def _make_command(tool: FunctionTool) -> click.Command:
    """Build a click.Command for a single MCP tool."""
    schema = tool.parameters or {}
    properties: dict[str, dict[str, Any]] = schema.get("properties", {})
    required_set = set(schema.get("required", []))

    params: list[click.Parameter] = []
    for prop, prop_schema in properties.items():
        params.extend(_options_for_property(prop, prop_schema, prop in required_set))

    # Output-formatting flags, shared across all commands
    params.append(
        click.Option(["--raw/--pretty", "_raw"], is_flag=True, default=False, help="Compact JSON instead of indented."),
    )

    def _callback(**kwargs: Any) -> None:
        raw = kwargs.pop("_raw", False)
        ctx = click.get_current_context()
        explicit_properties = {
            prop for prop in properties if ctx.get_parameter_source(prop) is ParameterSource.COMMANDLINE
        }
        # Drop sentinel flags belonging to compound adapters from the user-visible kwargs.
        tool_args = _reassemble_args(properties, kwargs, explicit_properties=explicit_properties)
        if tool.name == "create_event" and not tool_args.get("is_all_day") and "end" not in tool_args:
            raise click.UsageError("Timed events require --end. For one day, use --is-all-day with --start YYYY-MM-DD.")
        _dispatch(tool.name, tool_args, raw=raw)

    return click.Command(
        name=_kebab(tool.name),
        params=params,
        callback=_callback,
        help=(tool.description or "").strip() or None,
    )


def _dispatch(tool_name: str, args: dict[str, Any], *, raw: bool) -> None:
    """Call into FastMCP and print the result as JSON to stdout."""

    async def _go() -> Any:
        app = _get_app()
        return await app.call_tool(tool_name, args)

    try:
        result = asyncio.run(_go())
    except Exception as exc:  # ruff: ignore[catch-exception-or-base-exception] — surface any tool / Graph error as a click error
        click.echo(f"error: {exc}", err=True)
        sys.exit(1)

    payload = _result_to_json(result)
    if raw:
        click.echo(json.dumps(payload, default=str, ensure_ascii=False))
    else:
        click.echo(json.dumps(payload, default=str, ensure_ascii=False, indent=2))


def _result_to_json(result: Any) -> Any:
    """Unwrap a FastMCP ToolResult into the inner Python value."""
    # FastMCP returns a ToolResult; structured_content / data / content[0].text is the payload
    for attr in ("structured_content", "data"):
        if hasattr(result, attr):
            value = getattr(result, attr)
            if value is not None:
                return value
    content = getattr(result, "content", None)
    if content:
        first = content[0]
        text = getattr(first, "text", None)
        if text:
            try:
                return json.loads(text)
            except (TypeError, ValueError):
                return text
    return result


# ---------------------------------------------------------------------------
# Group assembly.
# ---------------------------------------------------------------------------


def _tool_sort_key(tool: FunctionTool) -> str:
    return tool.name


def _build_root() -> click.Group:
    """Inspect FastMCP tools and assemble click groups by source module."""
    # Importing tools triggers registration onto a throwaway FastMCP instance.
    # We do this lazily here (instead of at module import) so `--help` for the
    # bare `ms365` command works without env-var bootstrap.
    from fastmcp import FastMCP

    from .tools import register_all

    introspection_app: FastMCP = FastMCP(name="ms365-introspect")
    register_all(introspection_app)

    from fastmcp.tools.function_tool import FunctionTool as _FunctionTool

    tools = asyncio.run(introspection_app.list_tools())
    by_module: dict[str, list[FunctionTool]] = {}
    for tool in tools:
        if not isinstance(tool, _FunctionTool):
            continue
        fn: Callable[..., Any] | None = getattr(tool, "fn", None)
        module_path = getattr(fn, "__module__", "") if fn is not None else ""
        module_name = module_path.rsplit(".", 1)[-1] or "misc"
        by_module.setdefault(module_name, []).append(tool)

    root = click.Group(
        name="ms365",
        help=(
            "Command-line surface for the ms365-mcp Microsoft Graph tools.\n\n"
            "Every MCP tool is exposed as a subcommand under its domain group "
            "(mail, calendar, rules, tasks, contacts, misc). Reads credentials "
            "from the same env vars as the server: MS365_TENANT_ID, "
            "MS365_CLIENT_ID, MS365_CLIENT_SECRET, MS365_DEFAULT_UPN."
        ),
    )

    for module_name in sorted(by_module.keys()):
        group = click.Group(
            name=module_name,
            help=f"{module_name.title()} tools.",
        )
        for tool in sorted(by_module[module_name], key=_tool_sort_key):
            group.add_command(_make_command(tool))
        root.add_command(group)

    return root


def main() -> None:
    """Entry point installed as the ``ms365`` console script."""
    _build_root()()


if __name__ == "__main__":
    main()
