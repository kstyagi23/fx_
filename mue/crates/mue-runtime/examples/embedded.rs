//! cargo run -p mue-runtime --example embedded -- path/to/settings.env
use mue_core::{Engine, EngineConfig, Error, Event, Limits, Result, ToolDefinition, ToolOutput};
use mue_runtime::{
    CancellationToken, Environment, OpenAiProvider, ProviderConfig, RunOptions, Tool, ToolContext,
    ToolFuture, ToolRegistry, run_turn,
};
use serde_json::{Value, json};
use std::path::Path;

struct Greeting;

impl Tool for Greeting {
    fn definition(&self) -> ToolDefinition {
        ToolDefinition {
            name: "greet".into(),
            description: "Return a greeting for a name.".into(),
            input_schema: json!({
                "type":"object",
                "properties":{"name":{"type":"string"}},
                "required":["name"],
                "additionalProperties":false
            }),
            idempotent: true,
            writes: false,
        }
    }

    fn execute<'a>(
        &'a self,
        _id: &'a str,
        input: Value,
        _context: &'a ToolContext,
    ) -> ToolFuture<'a> {
        Box::pin(async move {
            let name = input["name"]
                .as_str()
                .filter(|name| name.len() <= 256)
                .ok_or_else(|| Error::new("arguments", "name must be a short string"))?;
            Ok(ToolOutput::success(format!("Hello, {name}.")))
        })
    }
}

#[tokio::main(flavor = "current_thread")]
async fn main() -> Result<()> {
    let path = std::env::args()
        .nth(1)
        .ok_or_else(|| Error::new("usage", "supply an environment-file path"))?;
    let config = ProviderConfig::from_environment(&Environment::load(Some(Path::new(&path)))?)?;
    let mut tools = ToolRegistry::new();
    tools.register(Greeting)?;
    let mut engine = Engine::new(
        EngineConfig {
            model: config.model.clone(),
            model_options: config.model_options.clone(),
            instructions: "Use the registered tool to complete the task.".into(),
            limits: Limits::default(),
            ..EngineConfig::default()
        },
        tools.definitions(),
    )?;
    engine.submit("Use greet to greet Ada, then repeat its answer.")?;
    let context = ToolContext::new(Path::new("."), CancellationToken::new())?;
    let result = run_turn(
        &mut engine,
        &OpenAiProvider::new(config)?,
        &tools,
        &context,
        None,
        &RunOptions::default(),
        &mut |event| {
            if let Event::TextDelta { delta } = event {
                print!("{delta}");
            }
        },
    )
    .await?;
    println!("\n{:?}", result.stop_reason);
    Ok(())
}
