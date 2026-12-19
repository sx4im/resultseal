# Product Specification

## Problem

Tool-using agents and workflow systems often collapse transport status, parsed output, semantic completeness, freshness, target identity, and real-world effect into one binary success value. This lets empty or partial observations become confident factual claims.

## Product promise

ResultSeal gives developers a deterministic, framework-neutral way to decide whether a tool observation is eligible to support a downstream claim. It enforces the evidence requirements in a contract. The caller verifies the evidence source.

## Primary users

The first users are developers building MCP servers, HTTP tools, CLI tools, coding-agent integrations, and workflow automations. They should be able to use ResultSeal without adopting an agent framework or sending data to a hosted service.

## Features

| Feature | Required behavior |
|---|---|
| Typed observation envelope | Versioned, JSON-serializable representation separating transport and semantic truth. |
| Pure promotion rules | Deterministic sealing decision with explicit reason codes. |
| Adapters | JSON, HTTP, YAML, MCP, command output and claims without dispatch evidence. |
| Offline negative-test runner | Reproducible fixtures for empty, partial, stale, wrong-target, unverified, and valid results. |
| CI-friendly CLI | Stable commands, exit codes, Markdown, JSON, JUnit and SARIF reports with no model or network dependency. |

## Success criteria

A new user can install ResultSeal, try an empty lookup and obtain a seal for an explicit absence signal in under five minutes using the [README](../../README.md). Repeated checks with the same inputs, version and clock give identical decision records.

## Explicit non-goals

ResultSeal is not a proxy, dashboard, policy engine, receipt standard, authorization service, retry manager, LLM judge, agent orchestrator, database verifier, or universal MCP test platform.

