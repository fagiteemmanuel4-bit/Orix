import os
import json
import subprocess
import sys
import click
import yaml
from rich.panel import Panel
from rich.table import Table
from orix.core.ai_builder import AIBuilder
from orix.core.agent import AgentSession
from orix.core.diagnostics import EnvironmentDiagnostics
from orix.core.orchestrator import Orchestrator
from orix.core.plugin_manager import PluginManager
from orix.core.scaffolding import SUPPORTED_DATABASES, SUPPORTED_FRAMEWORKS, scaffold_project
from orix.core.ui import TUI, console

# Path to the current directory where the package is installed
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEMPLATES_DIR = os.path.join(BASE_DIR, "templates")
PLUGINS_DIR = os.path.join(BASE_DIR, "plugins")

@click.group(invoke_without_command=True)
@click.option("--config", is_flag=True, help="Open interactive config editor and exit.")
@click.version_option(version="3.1.0", prog_name="orix")
@click.pass_context
def cli(ctx, config):
    """Orix: a modular developer environment and engineering CLI."""
    if config:
        from orix.core.config_tui import run_config_tui

        run_config_tui()
        ctx.exit()
    if ctx.invoked_subcommand is None:
        click.echo(ctx.get_help())

@cli.command()
@click.argument("project_name", required=False)
@click.option("--framework", help="Framework to use.")
@click.option("--docker/--no-docker", default=None, help="Include Docker setup.")
@click.option("--auth/--no-auth", default=None, help="Include Auth logic.")
@click.option("--spec", type=click.Path(exists=True), help="Path to an Orix YAML spec.")
@click.option("--output", type=click.Path(), default=None, help="Absolute or relative output path.")
def create(project_name, framework, docker, auth, spec, output):
    """Create a new project."""
    orchestrator = Orchestrator(TEMPLATES_DIR, PLUGINS_DIR)

    if spec:
        spec_data = orchestrator.load_spec(spec)
        project_name = spec_data.get("project_name")
        framework = spec_data.get("framework")
        docker = spec_data.get("docker")
        auth = spec_data.get("auth")
        output = spec_data.get("output", output)

    if not project_name:
        TUI.display_banner()
        project_name = TUI.prompt_project_name()

    available_frameworks = [p.name for p in orchestrator.plugin_manager.get_plugins_by_type("framework")]

    if not framework:
        framework = TUI.prompt_framework(available_frameworks)

    if framework not in available_frameworks:
        console.print(f"[bold red]Error:[/bold red] Framework '{framework}' is not supported.")
        return

    plugin = orchestrator.plugin_manager.get_plugin_by_name(framework)

    options = {
        "docker": docker,
        "auth": auth
    }

    if project_name and (options["docker"] is None or options["auth"] is None):
        questions = plugin.get_questions()
        remaining_questions = [q for q in questions if options.get(q['name']) is None]
        if remaining_questions:
            new_options = TUI.prompt_options(remaining_questions)
            options.update(new_options)

    if not output:
        output = project_name

    with console.status(f"[bold green]Generating {framework} project: {project_name}..."):
        try:
            path = orchestrator.generate(output, framework, options)
            console.print(f"\n[bold green]Success![/bold green] Project created at: [cyan]{path}[/cyan]")
        except Exception as e:
            console.print(f"\n[bold red]Error:[/bold red] {str(e)}")

@cli.command()
@click.argument("project_name")
@click.option("--framework", "framework", required=True, type=click.Choice(SUPPORTED_FRAMEWORKS, case_sensitive=False), help="Framework to scaffold.")
@click.option("--database", type=click.Choice(SUPPORTED_DATABASES, case_sensitive=False), default="sqlite", show_default=True, help="Database backend for supported Python frameworks.")
@click.option("--docker/--no-docker", default=False, help="Include a Dockerfile and, where applicable, Compose configuration.")
@click.option("--output-dir", type=click.Path(file_okay=False), default=".", show_default=True, help="Parent directory for the generated project.")
def scaffold(project_name, framework, database, docker, output_dir):
    """Generate a starter project for Django, FastAPI, Next.js, React, or Flutter."""
    try:
        path = scaffold_project(project_name, framework, output_dir, database=database, docker=docker)
        console.print(f"\n[bold green]Success![/bold green] Project created at: [cyan]{path}[/cyan]")
    except (FileExistsError, ValueError, OSError) as exc:
        console.print(f"[bold red]Scaffolding failed:[/bold red] {exc}")
        raise click.ClickException(str(exc)) from exc


@cli.command()
@click.argument("source", required=True)
def plugin_install(source):
    """Install a plugin from a local path or git repository."""
    manager = PluginManager(PLUGINS_DIR)
    try:
        installed = manager.install_plugin(source)
        manager.load_plugins()
        console.print(f"[bold green]Installed plugins:[/bold green] {', '.join(installed)}")
    except Exception as e:
        console.print(f"[bold red]Error:[/bold red] {str(e)}")

@cli.command()
@click.argument("name", required=True)
def plugin_remove(name):
    """Remove a plugin by name."""
    manager = PluginManager(PLUGINS_DIR)
    try:
        path = manager.remove_plugin(name)
        manager.load_plugins()
        console.print(f"[bold green]Removed plugin:[/bold green] {path}")
    except Exception as e:
        console.print(f"[bold red]Error:[/bold red] {str(e)}")

@cli.command()
def plugin_list():
    """List installed framework plugins."""
    manager = PluginManager(PLUGINS_DIR)
    manager.load_plugins()
    frameworks = [p.name for p in manager.get_plugins_by_type("framework")]
    if not frameworks:
        console.print("[bold yellow]No framework plugins installed.[/bold yellow]")
        return
    console.print("[bold green]Installed frameworks:[/bold green]")
    for framework in frameworks:
        console.print(f"- {framework}")

@cli.command()
def ai_build():
    """Use an AI model to generate an Orix YAML spec and scaffold a project."""
    TUI.display_ai_builder_banner()
    endpoint = TUI.prompt_ai_endpoint()
    api_key = TUI.prompt_api_key()
    model = TUI.prompt_ai_model()
    prompt_text = TUI.prompt_ai_prompt()

    builder = AIBuilder(endpoint, api_key, model)
    try:
        spec_data = builder.build_spec(prompt_text)
        if not spec_data:
            raise ValueError("AI did not return a valid spec.")

        yaml_path = os.path.join(os.getcwd(), "orix_ai_spec.yaml")
        with open(yaml_path, "w", encoding="utf-8") as f:
            yaml.safe_dump(spec_data, f)

        console.print(f"[bold green]AI spec written to:[/bold green] {yaml_path}")
        console.print("[bold green]Generating project from AI spec...[/bold green]")

        orchestrator = Orchestrator(TEMPLATES_DIR, PLUGINS_DIR)
        project_name = spec_data.get("project_name") or "ai-project"
        output = spec_data.get("output", project_name)
        framework = spec_data.get("framework")

        if not framework:
            raise ValueError("AI spec must include a framework.")

        orchestrator.generate(output, framework, {
            "docker": spec_data.get("docker"),
            "auth": spec_data.get("auth"),
        })
        console.print(f"[bold green]Success![/bold green] Project generated at: [cyan]{output}[/cyan]")
    except Exception as e:
        console.print(f"[bold red]Error:[/bold red] {str(e)}")

@cli.command()
@click.option("--mode", default="interactive", type=click.Choice(["plan", "interactive", "force"]), help="Agent mode to use: plan, interactive, force.")
@click.option("--prompt", default=None, help="Initial prompt for the agent.")
@click.option("--image", default=None, help="Optional image guidance path.")
@click.option("--dry-run/--no-dry-run", default=False, help="Preview edits without applying them.")
@click.option("--force/--no-force", default=False, help="Auto-approve edits without confirmation.")
@click.option("--guidance", type=click.Path(exists=True), default=None, help="Optional guidance file path.")
def agent(mode: str, prompt: str, image: str, dry_run: bool, force: bool, guidance: str):
    """Enter the Orix agent workspace for natural language coding."""
    guidance_path = guidance or (
        os.path.join(BASE_DIR, "../AGENTS.md")
        if os.path.exists(os.path.join(BASE_DIR, "../AGENTS.md"))
        else os.path.join(os.getcwd(), "AGENTS.md")
    )
    session = AgentSession(
        root_path=os.getcwd(),
        mode=mode,
        guidance_path=guidance_path,
        image_path=image,
        initial_prompt=prompt,
        dry_run=dry_run,
        force=force,
    )
    session.run()

@cli.command()
@click.argument("command", nargs=-1, required=True)
def run(command):
    """Run a shell command and display output."""
    try:
        result = subprocess.run(list(command), capture_output=True, text=True, shell=False)
        console.print(f"[bold green]Exit code:[/bold green] {result.returncode}")
        if result.stdout:
            console.print(Panel(result.stdout, title="stdout", border_style="green"))
        if result.stderr:
            console.print(Panel(result.stderr, title="stderr", border_style="red"))
    except Exception as e:
        console.print(f"[bold red]Error running command:[/bold red] {e}")

@cli.command()
def analyze():
    """Analyze piped stdin content such as diffs or logs."""
    if sys.stdin.isatty():
        console.print("[bold yellow]No stdin detected. Pipe content into orix analyze.[/bold yellow]")
        return
    content = sys.stdin.read()
    lines = content.splitlines()
    additions = [l for l in lines if l.startswith("+") and not l.startswith("+++")]
    deletions = [l for l in lines if l.startswith("-") and not l.startswith("---")]
    errors = [l for l in lines if "error" in l.lower() or "exception" in l.lower()]
    table = Table(title="Analysis Summary")
    table.add_column("Metric")
    table.add_column("Count", justify="right")
    table.add_row("Lines", str(len(lines)))
    table.add_row("Additions", str(len(additions)))
    table.add_row("Deletions", str(len(deletions)))
    table.add_row("Errors/Exceptions", str(len(errors)))
    console.print(table)
    if additions:
        console.print(Panel("\n".join(additions[:20]), title="Additions (sample)", border_style="green"))
    if deletions:
        console.print(Panel("\n".join(deletions[:20]), title="Deletions (sample)", border_style="red"))
    if errors:
        console.print(Panel("\n".join(errors[:20]), title="Errors (sample)", border_style="yellow"))

@cli.command()
def diagnose():
    """Run environment diagnostics."""
    results = EnvironmentDiagnostics.run()
    console.print(EnvironmentDiagnostics.format_report(results))


@cli.command()
@click.argument("idea", required=True)
@click.option("--output-dir", type=click.Path(), default=None, help="Custom directory for architecture output files.")
def architect(idea, output_dir):
    """Generate architecture design and build plan from a project idea description."""
    from orix.core.architect import Architect
    try:
        arch = Architect()
        res = arch.generate_spec(idea, target_dir=output_dir)
        console.print("[bold green]Success![/bold green] Architectural specifications generated successfully:")
        console.print(f"- Architecture Spec: [cyan]{res['architecture']}[/cyan]")
        console.print(f"- Build Plan: [cyan]{res['plan']}[/cyan]")
        console.print(f"- Decisions Log: [cyan]{res['decisions']}[/cyan]")
    except Exception as e:
        console.print(f"[bold red]Error:[/bold red] {str(e)}")


@cli.command()
@click.argument("idea", required=False)
@click.option("--resume/--no-resume", default=True, help="Resume from the last saved checkpoint.")
@click.option("--dry-run/--no-dry-run", default=False, help="Simulate stages without making directory edits.")
@click.option("--output", type=click.Path(), default=None, help="Output directory path.")
def forge(idea, resume, dry_run, output):
    """Execute a multi-stage resumable project scaffolding workflow."""
    from orix.core.forge import ForgeWorkflow

    workflow = ForgeWorkflow(TEMPLATES_DIR, PLUGINS_DIR)

    # If not resuming and no idea was passed, print error
    if not resume and not idea:
        console.print("[bold red]Error:[/bold red] You must provide a project idea description when starting a new forge workflow.")
        return

    checkpoint = workflow.load_checkpoint()
    if resume and not idea:
        if not checkpoint or not checkpoint.get("idea"):
            console.print("[bold red]Error:[/bold red] No saved checkpoint found to resume. Please provide a project idea.")
            return
        idea = checkpoint.get("idea")

    console.print(f"[bold green]Starting Orix Forge:[/bold green] [cyan]'{idea}'[/cyan]\n")

    for step in workflow.run(idea=idea, resume=resume, dry_run=dry_run, output_path=output):
        status = step.get("status")
        stage = step.get("stage")
        message = step.get("message")

        if status == "starting":
            console.print(f"[yellow]▶ {stage.upper()}...[/yellow] {message}")
        elif status == "success":
            console.print(f"[green]✔ {stage.upper()}:[/green] Completed.")
        elif status == "skipped":
            console.print(f"[blue]ℹ {stage.upper()}:[/blue] Already completed, skipping.")
        elif status == "failed":
            console.print(f"\n[bold red]✖ {stage.upper()} FAILED:[/bold red] {message}")
            if "explanation" in step:
                console.print(f"\n[bold yellow]Explanation & Help:[/bold yellow]\n{step['explanation']}")
            return
        elif status == "complete":
            console.print(f"\n[bold green]★ FORGE COMPLETE! ★[/bold green]\n")
            if not dry_run:
                summary = step.get("state", {}).get("report_summary", "")
                console.print(summary)
            else:
                console.print("[yellow]Dry-run finished. No project directories were created.[/yellow]")


@cli.command()
def doctor():
    """Diagnose workspace health and security configurations."""
    from orix.core.doctor import OrixDoctor

    doc = OrixDoctor(os.getcwd())
    report = doc.run_diagnostics()

    scores = report["scores"]
    findings = report["findings"]

    console.print("\n[bold green]⚕ Orix Project Health Diagnosis ⚕[/bold green]\n")

    table = Table(title="Health Scores", border_style="cyan")
    table.add_column("Category", style="cyan")
    table.add_column("Score", justify="right")

    for category, score in scores.items():
        color = "green" if score >= 80 else ("yellow" if score >= 50 else "red")
        table.add_row(category, f"[{color}]{score}/100[/{color}]")

    console.print(table)
    console.print()

    if findings:
        console.print("[bold yellow]⚠️  Diagnostics Findings:[/bold yellow]")
        for f in findings:
            color = "red" if f["severity"] == "CRITICAL" else ("orange3" if f["severity"] == "HIGH" else "yellow")
            console.print(f"  [[bold {color}]{f['severity']}[/bold {color}]] {f['category']}: {f['message']}")
        console.print()
    else:
        console.print("[bold green]✔ Excellent! No critical issues or security vulnerability patterns detected.[/bold green]\n")

    console.print(Panel(report["scoring_model"], title="Scoring Methodology Documentation", border_style="blue"))


@cli.command()
@click.argument("target", type=click.Path(exists=True), required=False)
@click.option("--symbol", help="Explain a specific class or function symbol in the code.")
def explain(target, symbol):
    """Generate professional explanation of a file, directory, or symbol."""
    from orix.core.explain import OrixExplain
    from rich.syntax import Syntax

    explainer = OrixExplain(os.getcwd())
    try:
        if symbol:
            report = explainer.explain_symbol(symbol)
            console.print(f"\n[bold green]✦ Orix Code Explanation: Symbol '{symbol}' ✦[/bold green]\n")
            console.print(f"[bold cyan]● Symbol Type:[/bold cyan] {report['symbol_type']}")
            console.print(f"[bold cyan]● Defined In:[/bold cyan] {report['path']}")
            console.print()
            console.print(f"[bold cyan]● Purpose:[/bold cyan]\n  {report['purpose']}")
            console.print()
            console.print("[bold cyan]● Code Definition Block:[/bold cyan]")
            console.print(Panel(Syntax(report['text'], "python", line_numbers=True, theme="monokai")))
            console.print()
            if report.get("dependencies"):
                console.print("[bold cyan]● Dependencies & Imports:[/bold cyan]")
                for dep in report["dependencies"]:
                    console.print(f"  - {dep}")
                console.print()
            console.print(f"[bold cyan]● Execution Flow:[/bold cyan]\n  {report['execution_flow']}")
            console.print()
            return

        if not target:
            target = "."

        report = explainer.explain_path(target)

        console.print(f"\n[bold green]✦ Orix Code Explanation: {report['path']} ✦[/bold green]\n")

        console.print(f"[bold cyan]● Purpose:[/bold cyan]\n  {report['purpose']}")
        console.print()

        if report["type"] in ("file", "binary_file"):
            if "dependencies" in report and report["dependencies"]:
                console.print("[bold cyan]● Dependencies & Imports:[/bold cyan]")
                for dep in report["dependencies"]:
                    console.print(f"  - {dep}")
                console.print()

            if "important_functions" in report and report["important_functions"]:
                console.print("[bold cyan]● Important Functions & Classes:[/bold cyan]")
                for fn in report["important_functions"]:
                    console.print(f"  - {fn}")
                console.print()

        elif report["type"] == "directory":
            if "subdirectories" in report and report["subdirectories"]:
                console.print("[bold cyan]● Subdirectories:[/bold cyan]")
                for sd in report["subdirectories"]:
                    console.print(f"  - {sd}/")
                console.print()

            if "files" in report and report["files"]:
                console.print("[bold cyan]● Top-level Files:[/bold cyan]")
                for f in report["files"]:
                    console.print(f"  - {f}")
                console.print()

        console.print(f"[bold cyan]● Execution Flow:[/bold cyan]\n  {report['execution_flow']}")
        console.print()

        if "risks" in report and report["risks"]:
            console.print("[bold red]● Potential Risks & Recommendations:[/bold red]")
            for risk in report["risks"]:
                console.print(f"  - {risk}")
            console.print()

        if report.get("warning"):
            console.print(f"[bold yellow]⚠️  Warning:[/bold yellow] {report['warning']}\n")

    except Exception as e:
        console.print(f"[bold red]Error explaining target:[/bold red] {str(e)}")


@cli.group()
def ai():
    """Manage and query Orix's intelligence layer and models."""
    pass


@ai.command(name="models")
def ai_models():
    """Detect and list status of available AI models and local providers."""
    from orix.core.ai_providers import OllamaProvider

    ollama = OllamaProvider({"provider": "ollama"})
    ollama_avail = "Available" if ollama.is_available() else "Unavailable / Not Running"

    openai_avail = "Configured" if os.getenv("OPENAI_API_KEY") else "Not configured"
    anthropic_avail = "Configured" if os.getenv("ANTHROPIC_API_KEY") else "Not configured"
    gemini_avail = "Configured" if os.getenv("GEMINI_API_KEY") else "Not configured"
    openrouter_avail = "Configured" if os.getenv("OPENROUTER_API_KEY") else "Not configured"

    table = Table(title="Orix Intelligence Layer Providers", border_style="cyan")
    table.add_column("Provider", style="cyan")
    table.add_column("Status", justify="left")

    table.add_row("Ollama (Local)", f"[green]{ollama_avail}[/green]" if "Available" in ollama_avail else f"[yellow]{ollama_avail}[/yellow]")
    table.add_row("OpenAI (Cloud)", f"[green]{openai_avail}[/green]" if "Configured" in openai_avail else f"[yellow]{openai_avail}[/yellow]")
    table.add_row("Anthropic (Cloud)", f"[green]{anthropic_avail}[/green]" if "Configured" in anthropic_avail else f"[yellow]{anthropic_avail}[/yellow]")
    table.add_row("Gemini (Cloud)", f"[green]{gemini_avail}[/green]" if "Configured" in gemini_avail else f"[yellow]{gemini_avail}[/yellow]")
    table.add_row("OpenRouter (Cloud)", f"[green]{openrouter_avail}[/green]" if "Configured" in openrouter_avail else f"[yellow]{openrouter_avail}[/yellow]")

    console.print(table)


@cli.group()
def memory():
    """Inspect and manage project-scoped memory store."""
    pass


@memory.command(name="list")
def memory_list():
    """List all categories and entries in project memory."""
    from orix.core.memory import LocalMemoryStore
    store = LocalMemoryStore()
    data = store.get_all()

    table = Table(title="Orix Project Memory Storage", border_style="magenta")
    table.add_column("Category", style="cyan")
    table.add_column("Size / Count", justify="right")

    for key, val in data.items():
        count = len(val) if isinstance(val, (list, dict)) else 1
        table.add_row(key, str(count))

    console.print(table)


@memory.command(name="show")
@click.argument("category", required=True)
def memory_show(category):
    """Show details of a specific memory category."""
    from orix.core.memory import LocalMemoryStore
    store = LocalMemoryStore()
    data = store.query(category)

    if data is None:
        console.print(f"[bold red]Error:[/bold red] Category '{category}' not found in memory.")
        return

    console.print(f"\n[bold magenta]✦ Project Memory Category: {category} ✦[/bold magenta]\n")
    console.print_json(data=data)


@memory.command(name="remove")
@click.argument("category", required=True)
@click.option("--key", help="Specific nested key to remove within the category.")
def memory_remove(category, key):
    """Remove an entire memory category or a specific nested key."""
    from orix.core.memory import LocalMemoryStore
    store = LocalMemoryStore()

    success = store.delete_key(category, key)
    if success:
        target = f"nested key '{key}' from category '{category}'" if key else f"category '{category}'"
        console.print(f"[bold green]Success![/bold green] Removed {target} from project memory.")
    else:
        console.print(f"[bold red]Error:[/bold red] Failed to locate category or sub-key.")


@cli.command(name="eval")
@click.option("--json", "json_output", is_flag=True, help="Print machine-readable JSON results.")
@click.option("--output", type=click.Path(dir_okay=False), default=None, help="Write the JSON scorecard to a file.")
def run_eval(json_output, output):
    """Run independent, behavior-verified coding-agent benchmarks."""
    import json
    from orix.core.eval import OrixEvaluationSuite

    suite = OrixEvaluationSuite()
    if not json_output:
        console.print("\n[bold green]Orix Agent Evaluation[/bold green]\n")
        console.print("[dim]Each task is checked independently; agent claims are not accepted as proof.[/dim]")
    try:
        if json_output:
            results = suite.run_evaluations()
        else:
            with console.status("[bold cyan]Running benchmark tasks in temporary workspaces..."):
                results = suite.run_evaluations()
    except KeyboardInterrupt:
        console.print("[bold yellow]Evaluation interrupted.[/bold yellow]")
        raise click.exceptions.Exit(130)

    passed = sum(1 for item in results if item.get("status") == "passed")
    failed = sum(1 for item in results if item.get("status") == "failed")
    errors = sum(1 for item in results if item.get("status") in {"error", "interrupted"})
    payload = {
        "schema_version": 1,
        "suite": "orix-agent-eval",
        "summary": {
            "total": len(results), "passed": passed, "failed": failed,
            "errors": errors,
            "pass_rate": round((passed / len(results)) * 100, 1) if results else 0.0,
        },
        "results": results,
    }
    serialized = json.dumps(payload, indent=2, ensure_ascii=False)
    if output:
        with open(output, "w", encoding="utf-8") as report_file:
            report_file.write(serialized + "\n")
        if not json_output:
            console.print(f"[green]JSON scorecard written to {output}[/green]")

    if json_output:
        click.echo(serialized)
    else:
        table = Table(title="Orix Evaluation Scorecard", border_style="cyan")
        table.add_column("Task", style="cyan")
        table.add_column("Scenario")
        table.add_column("Result", justify="center")
        table.add_column("Iterations", justify="right")
        table.add_column("Approx. tokens", justify="right")
        table.add_column("Duration", justify="right")
        table.add_column("Independent evidence")
        for item in results:
            status = item.get("status", "failed")
            label = {"passed": "[green]PASS[/green]", "failed": "[red]FAIL[/red]",
                     "error": "[yellow]ERROR[/yellow]", "interrupted": "[yellow]STOPPED[/yellow]"}.get(status, status.upper())
            table.add_row(
                item["id"], item["name"], label,
                str(item["iterations"]), f'{item["tokens_approx"]:,}',
                f'{item.get("duration_seconds", 0):.2f}s', item["notes"],
            )
        console.print(table)
        console.print(
            f"\n[bold]Score: {passed}/{len(results)} passed "
            f"({payload['summary']['pass_rate']}%)[/bold]  "
            f"[red]{failed} failed[/red]  [yellow]{errors} errors[/yellow]\n"
        )

    if failed or errors or len(results) != len(suite.tasks()):
        raise click.exceptions.Exit(1)


@cli.command(name="self-test")
def self_test():
    """Execute Orix's automated production release gate check."""
    from orix.core.selftest import OrixSelfTest

    console.print("\n[bold green]⚙ Orix Release Gate: Running self-test ⚙[/bold green]\n")

    tester = OrixSelfTest(os.getcwd())
    with console.status("[bold cyan]Executing comprehensive diagnostics..."):
        results = tester.run_all_checks()

    table = Table(title="Orix Component Readiness Matrix", border_style="cyan")
    table.add_column("Component", style="cyan")
    table.add_column("Readiness Status", justify="center")
    table.add_column("Diagnostics Detail / Info")

    all_passed = True
    for r in results:
        status_str = "[green]✓ PASS[/green]" if r["status"] else "[red]✗ FAIL[/red]"
        if not r["status"]:
            all_passed = False
        table.add_row(r["name"], status_str, r["details"])

    console.print(table)
    if all_passed:
        console.print("\n[bold green]★ PRODUCTION RELEASE CANDIDATE VALIDATED SUCCESSFULLY! ★[/bold green]\n")
    else:
        console.print("\n[bold red]✖ RELEASE CANDIDATE REJECTED: Minor component errors detected. ✖[/bold red]\n")
        sys.exit(1)


@cli.command()
@click.option("--clear", is_flag=True, help="Clear all stored cost logs.")
def cost(clear):
    """Show detailed input/output tokens and cost estimates for AI providers."""
    from orix.core.cost_tracker import CostTracker
    tracker = CostTracker(os.getcwd())

    if clear:
        tracker.clear()
        console.print("[bold green]Success![/bold green] Clear cost history complete.")
        return

    summary = tracker.get_summary()
    transactions = summary["transactions"]

    console.print("\n[bold green]💰 Orix Token & Cost intelligence Dashboard 💰[/bold green]\n")

    if not transactions:
        console.print("[yellow]No token usage recorded yet. Start an Orix Agent session or run Forge to log transactions.[/yellow]\n")
        return

    table = Table(title="Model Cost Breakdown (ESTIMATES)", border_style="cyan")
    table.add_column("Provider", style="cyan")
    table.add_column("Model")
    table.add_column("Input (Tokens)", justify="right")
    table.add_column("Output (Tokens)", justify="right")
    table.add_column("Estimated Input Cost ($)", justify="right")
    table.add_column("Estimated Output Cost ($)", justify="right")
    table.add_column("Estimated Total Cost ($)", justify="right")

    for t in transactions:
        table.add_row(
            t["provider"],
            t["model"],
            f"{t['input_tokens']:,}",
            f"{t['output_tokens']:,}",
            f"${t['input_cost']:.6f}",
            f"${t['output_cost']:.6f}",
            f"${t['total_cost']:.6f}"
        )

    console.print(table)
    console.print()

    summary_panel = (
        f"[bold white]Summary of Project Session Tasks:[/bold white]\n"
        f"  - Total API calls recorded: [cyan]{summary['transactions_count']}[/cyan]\n"
        f"  - Cumulative Input Tokens: [cyan]{summary['total_input_tokens']:,}[/cyan]\n"
        f"  - Cumulative Output Tokens: [cyan]{summary['total_output_tokens']:,}[/cyan]\n"
        f"  - Total Accrued Cost estimate: [bold green]${summary['total_cost']:.6f}[/bold green]\n"
    )
    console.print(Panel(summary_panel, title="Intelligence Session Cost", border_style="green"))


@cli.command()
@click.option("--bundle", type=click.Path(), default=None, help="Path to output bundle (.so)")
@click.option("--langs", multiple=True, help="Language=git_repo pairs, e.g. python=https://... (can repeat)")
def setup_treesitter(bundle: str, langs: tuple):
    """Build or update the tree-sitter language bundle used by Orix.

    Example: orix setup-treesitter --langs python=https://github.com/tree-sitter/tree-sitter-python.git
    """
    from orix.core.treesitter_helper import build_language_bundle, get_default_bundle_path

    repo_map = {}
    for entry in langs:
        if "=" in entry:
            k, v = entry.split("=", 1)
            repo_map[k.strip()] = v.strip()

    bundle_path = bundle or str(get_default_bundle_path())
    try:
        path = build_language_bundle(bundle_path, repo_map or None)
        console.print(f"[bold green]Tree-sitter bundle built at:[/bold green] {path}")
    except Exception as e:
        console.print(f"[bold red]Failed to build tree-sitter bundle:[/bold red] {e}")


# --- Persistent engineering control plane ---
def _task_engine():
    """Build the task engine and load installed Orix agent adapter entry points."""
    from importlib import metadata
    from orix.core.task_engine import AgentRegistry, TaskEngine

    registry = AgentRegistry()
    from orix.core.agent_coordinator import register_builtin_adapters
    register_builtin_adapters(registry)
    discovered = metadata.entry_points()
    adapters = discovered.select(group="orix.agents") if hasattr(discovered, "select") else discovered.get("orix.agents", [])
    for entry in adapters:
        loaded = entry.load()
        adapter = loaded() if isinstance(loaded, type) else loaded
        registry.register(adapter)
    try:
        concurrency = int(os.getenv("ORIX_TASK_CONCURRENCY", "2"))
    except ValueError as exc:
        raise click.ClickException("ORIX_TASK_CONCURRENCY must be a positive integer.") from exc
    if concurrency < 1:
        raise click.ClickException("ORIX_TASK_CONCURRENCY must be a positive integer.")
    return TaskEngine(os.getcwd(), registry=registry, max_concurrency=concurrency)



@cli.group(name="agents")
def agents_group():
    """Discover and inspect locally installed coding agents."""
    pass


@agents_group.command(name="list")
def agents_list():
    """List first-party coding agents detected on this computer."""
    from orix.core.agent_coordinator import builtin_agent_adapters

    table = Table(title="Local Coding Agents")
    table.add_column("Agent", style="cyan")
    table.add_column("Command")
    table.add_column("Availability")
    table.add_column("Version")
    table.add_column("Sign-in")
    for adapter in builtin_agent_adapters():
        item = adapter.availability()
        table.add_row(
            item.name,
            item.executable,
            "[green]Installed[/green]" if item.installed else "[dim]Not found[/dim]",
            item.version or "—",
            "Use the agent's own account",
        )
    console.print(table)
    console.print("Orix does not ask for or store model API keys.")
    console.print("Install and sign in to an agent using its own official CLI.")


@agents_group.command(name="run")
@click.option("--agent", "agent_name", required=True, help="Installed agent: codex, claude, or gemini.")
@click.option("--allow-write", is_flag=True, help="Allow the agent to modify files in this workspace.")
@click.option("--allow-shell", is_flag=True, help="Allow the agent to execute shell commands.")
@click.option("--timeout", "timeout_seconds", type=click.IntRange(min=1, max=14400), default=3600, show_default=True)
@click.argument("prompt")
def run_agent(agent_name, allow_write, allow_shell, timeout_seconds, prompt):
    """Run one coding task through the unified Orix coordinator."""
    if not allow_write or not allow_shell:
        raise click.ClickException(
            "Coding agents need explicit approval. Pass both --allow-write and --allow-shell "
            "to permit workspace edits and shell execution."
        )
    engine = _task_engine()
    try:
        task = engine.submit(
            agent_name,
            {"prompt": prompt, "timeout_seconds": timeout_seconds},
            permissions=("workspace.write", "shell.execute"),
            max_attempts=3,
            concurrency_key=os.getcwd(),
        )
        result = engine.run_task(task.id)
    except Exception as exc:
        raise click.ClickException(str(exc)) from exc
    console.print(f"Task: {result.id}")
    console.print(f"Agent: {result.agent}  |  Status: {result.status}")
    if result.output:
        console.print(str(result.output.get("result", "")))
    if result.status != "completed":
        raise click.ClickException(result.error or f"Agent task ended as {result.status}.")


@cli.group(name="task")
def task_group():
    """Queue, execute, inspect, resume, and govern engineering tasks."""
    pass


@task_group.command(name="agents")
def task_agents():
    """List installed agent adapters available to the control plane."""
    engine = _task_engine()
    names = engine.registry.names()
    if not names:
        console.print("[yellow]No agent adapters installed.[/yellow]")
        console.print("Install a Python package exposing the 'orix.agents' entry-point group.")
        return
    table = Table(title="Registered Orix Agents")
    table.add_column("Adapter", style="cyan")
    for name in names:
        table.add_row(name)
    console.print(table)


@task_group.command(name="submit")
@click.argument("agent_name")
@click.option("--input", "input_json", required=True, help="Task input as JSON.")
@click.option("--permission", "permissions", multiple=True, help="Explicit permission grant; repeat as needed.")
@click.option("--max-attempts", type=click.IntRange(min=1), default=3, show_default=True)
@click.option("--concurrency-key", default=None, help="Serialize tasks sharing this key (for example, a workspace).")
def task_submit(agent_name, input_json, permissions, max_attempts, concurrency_key):
    """Create a persistent queued task for a registered agent adapter."""
    try:
        payload = json.loads(input_json)
    except json.JSONDecodeError as exc:
        raise click.BadParameter(f"Invalid JSON input: {exc.msg}") from exc
    engine = _task_engine()
    try:
        created = engine.submit(
            agent_name, payload, permissions=permissions,
            max_attempts=max_attempts, concurrency_key=concurrency_key,
        )
    except Exception as exc:
        raise click.ClickException(str(exc)) from exc
    console.print(f"[green]Queued task:[/green] {created.id}")
    console.print(f"Agent: {created.agent}  |  Status: {created.status}")


@task_group.command(name="dispatch")
@click.option("--limit", type=click.IntRange(min=1), default=None)
def task_dispatch(limit):
    """Execute queued tasks using the configured bounded worker pool."""
    engine = _task_engine()
    if not engine.registry.names():
        raise click.ClickException("No agent adapters are installed. See 'orix task agents'.")
    results = engine.run_queued(limit=limit)
    if not results:
        console.print("[yellow]No queued tasks were dispatched.[/yellow]")
        return
    table = Table(title="Task Dispatch Results")
    table.add_column("Task ID")
    table.add_column("Agent")
    table.add_column("Status")
    table.add_column("Attempt", justify="right")
    for item in results:
        table.add_row(item.id, item.agent, item.status, str(item.attempt))
    console.print(table)


@task_group.command(name="list")
@click.option("--status", type=click.Choice(["queued", "running", "completed", "failed", "cancelled", "interrupted"]))
@click.option("--limit", type=click.IntRange(min=1), default=50, show_default=True)
def task_list(status, limit):
    """List persisted tasks and their current lifecycle states."""
    engine = _task_engine()
    table = Table(title="Orix Task Queue")
    table.add_column("Task ID")
    table.add_column("Agent")
    table.add_column("Status")
    table.add_column("Attempt", justify="right")
    table.add_column("Created")
    for item in engine.list_tasks(status=status, limit=limit):
        table.add_row(item.id, item.agent, item.status, f"{item.attempt}/{item.max_attempts}", item.created_at)
    console.print(table)


@task_group.command(name="show")
@click.argument("task_id")
def task_show(task_id):
    """Show task input, output, checkpoint, and execution metadata."""
    from dataclasses import asdict
    try:
        item = _task_engine().get(task_id)
    except Exception as exc:
        raise click.ClickException(str(exc)) from exc
    console.print_json(data=asdict(item))


@task_group.command(name="events")
@click.argument("task_id")
@click.option("--after", "after_id", type=click.IntRange(min=0), default=0)
def task_events(task_id, after_id):
    """Display structured execution events for a task."""
    engine = _task_engine()
    try:
        items = engine.events(task_id, after_id=after_id)
    except Exception as exc:
        raise click.ClickException(str(exc)) from exc
    for event in items:
        console.print_json(data={
            "id": event.id, "task_id": event.task_id, "type": event.event_type,
            "timestamp": event.timestamp, "payload": dict(event.payload),
        })


@task_group.command(name="resume")
@click.argument("task_id")
def task_resume(task_id):
    """Re-queue an interrupted task for an explicit, checkpoint-aware resume."""
    try:
        item = _task_engine().resume(task_id)
    except Exception as exc:
        raise click.ClickException(str(exc)) from exc
    console.print(f"[green]Task re-queued for resume:[/green] {item.id}")


@task_group.command(name="cancel")
@click.argument("task_id")
def task_cancel(task_id):
    """Cancel a queued task or request cooperative cancellation of a running task."""
    try:
        item = _task_engine().cancel(task_id)
    except Exception as exc:
        raise click.ClickException(str(exc)) from exc
    console.print(f"Task {item.id}: {item.status}")



# --- Durable workflows and governance ---
def _workflow_engine():
    from orix.core.workflows import WorkflowEngine
    return WorkflowEngine(os.getcwd(), task_engine=_task_engine())


@cli.group(name="workflow")
def workflow_group():
    """Create, run, approve, inspect, and audit multi-stage workflows."""
    pass


@workflow_group.command(name="start")
@click.option("--file", "definition_file", required=True, type=click.Path(exists=True, dir_okay=False, path_type=str),
              help="JSON workflow definition containing a name and ordered stages.")
def workflow_start(definition_file):
    """Create a durable workflow and run it until completion or an approval gate."""
    try:
        with open(definition_file, "r", encoding="utf-8") as handle:
            definition = json.load(handle)
        engine = _workflow_engine()
        workflow = engine.create(definition)
        result = engine.run(workflow.id)
    except (OSError, json.JSONDecodeError, ValueError, Exception) as exc:
        raise click.ClickException(str(exc)) from exc
    console.print(f"Workflow: {result.id}")
    console.print(f"Name: {result.name}  |  Status: {result.status}")
    if result.error:
        console.print(f"[yellow]{result.error}[/yellow]")
    if result.status in {"failed", "review_required"}:
        raise click.exceptions.Exit(1)


@workflow_group.command(name="run")
@click.argument("workflow_id")
def workflow_run(workflow_id):
    """Continue a queued, approval-cleared, or interrupted workflow."""
    try:
        result = _workflow_engine().run(workflow_id)
    except Exception as exc:
        raise click.ClickException(str(exc)) from exc
    console.print(f"Workflow {result.id}: {result.status}")
    if result.error:
        console.print(result.error)
    if result.status in {"failed", "review_required"}:
        raise click.exceptions.Exit(1)


@workflow_group.command(name="approve")
@click.argument("workflow_id")
@click.option("--stage", "stage_key", required=True, help="Stage waiting for approval.")
@click.option("--by", "approver", required=True, help="Human approver identity recorded in the audit log.")
def workflow_approve(workflow_id, stage_key, approver):
    """Record a human approval and continue the workflow."""
    try:
        engine = _workflow_engine()
        engine.approve(workflow_id, stage_key, approver)
        result = engine.run(workflow_id)
    except Exception as exc:
        raise click.ClickException(str(exc)) from exc
    console.print(f"Workflow {result.id}: {result.status}")
    if result.error:
        console.print(result.error)
    if result.status in {"failed", "review_required"}:
        raise click.exceptions.Exit(1)


@workflow_group.command(name="resume")
@click.argument("workflow_id")
def workflow_resume(workflow_id):
    """Resume an interrupted workflow from its last persisted stage/task checkpoint."""
    try:
        result = _workflow_engine().run(workflow_id)
    except Exception as exc:
        raise click.ClickException(str(exc)) from exc
    console.print(f"Workflow {result.id}: {result.status}")
    if result.error:
        console.print(result.error)
    if result.status in {"failed", "review_required"}:
        raise click.exceptions.Exit(1)


@workflow_group.command(name="list")
@click.option("--limit", type=click.IntRange(min=1), default=50, show_default=True)
def workflow_list(limit):
    """List persisted workflow runs."""
    try:
        items = _workflow_engine().list(limit=limit)
    except Exception as exc:
        raise click.ClickException(str(exc)) from exc
    table = Table(title="Orix Workflows")
    table.add_column("ID")
    table.add_column("Name")
    table.add_column("Status")
    table.add_column("Updated")
    for item in items:
        table.add_row(item.id, item.name, item.status, item.updated_at)
    console.print(table)


@workflow_group.command(name="show")
@click.argument("workflow_id")
def workflow_show(workflow_id):
    """Show workflow definition, Git baseline, and stage state."""
    from dataclasses import asdict
    try:
        engine = _workflow_engine()
        item = engine.get(workflow_id)
        console.print_json(data={
            "workflow": asdict(item),
            "stages": [asdict(stage) for stage in engine.stages(workflow_id)],
        })
    except Exception as exc:
        raise click.ClickException(str(exc)) from exc


@workflow_group.command(name="events")
@click.argument("workflow_id")
@click.option("--after", "after_id", type=click.IntRange(min=0), default=0)
def workflow_events(workflow_id, after_id):
    """Print the append-only workflow audit history."""
    from dataclasses import asdict
    try:
        events = _workflow_engine().events(workflow_id, after_id=after_id)
    except Exception as exc:
        raise click.ClickException(str(exc)) from exc
    for event in events:
        console.print_json(data=asdict(event))


@workflow_group.command(name="pr")
@click.argument("workflow_id")
@click.option("--title", required=True, help="Pull request title.")
@click.option("--body", required=True, help="Pull request description.")
@click.option("--base", default="main", show_default=True, help="Target branch.")
def workflow_pr(workflow_id, title, body, base):
    """Create a GitHub PR for a completed workflow with explicit PR permission."""
    try:
        url = _workflow_engine().create_pull_request(
            workflow_id, title=title, body=body, base=base,
        )
    except Exception as exc:
        raise click.ClickException(str(exc)) from exc
    console.print(f"Pull request created: {url}")


@cli.command(name="verify")
@click.argument("project", required=False, type=click.Path(exists=True, file_okay=False, path_type=str), default=".")
@click.option("--base", "base_ref", default=None, help="Compare changes against a Git ref, for example origin/main.")
@click.option("--timeout", "timeout_seconds", type=click.IntRange(min=1, max=14400), default=600, show_default=True)
@click.option("--json", "json_output", is_flag=True, help="Print the versioned machine-readable verification report.")
@click.option("--output", "output_path", type=click.Path(dir_okay=False, path_type=str), default=None, help="Write the JSON report to this file.")
@click.option("--policy", "policy_file", type=click.Path(exists=True, dir_okay=False, path_type=str), default=None, help="TOML verification policy file.")
@click.option("--baseline", "baseline_report", type=click.Path(exists=True, dir_okay=False, path_type=str), default=None, help="Previous JSON report for regression comparison.")
def verify_command(project, base_ref, timeout_seconds, json_output, output_path, policy_file, baseline_report):
    """Independently verify project syntax, tests, quality, security, and diff impact."""
    from orix.core.verification import VerificationEngine, VerificationError, write_report

    try:
        report = VerificationEngine().verify(
            project,
            base_ref=base_ref,
            timeout_seconds=timeout_seconds,
            policy_file=policy_file,
            baseline_report=baseline_report,
        )
        if output_path:
            saved = write_report(report, output_path)
            if not json_output:
                console.print(f"Report written to: {saved}")
    except (VerificationError, OSError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc

    if json_output:
        console.print_json(data=report.to_dict())
    else:
        table = Table(title="Orix Independent Verification")
        table.add_column("Check")
        table.add_column("Status")
        table.add_column("Duration", justify="right")
        table.add_column("Evidence")
        for item in report.checks:
            style = "green" if item.status == "passed" else "red" if item.status in {"failed", "error"} else "yellow"
            table.add_row(item.name, f"[{style}]{item.status}[/{style}]", f"{item.duration_seconds:.2f}s", item.summary)
        console.print(table)
        console.print(f"Overall: {report.status}")
        for warning in report.warnings:
            console.print(f"[yellow]Review:[/yellow] {warning}")

    if report.status != "verified":
        raise click.exceptions.Exit(1)


if __name__ == "__main__":
    cli()
