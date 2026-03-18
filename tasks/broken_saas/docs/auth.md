# Authentication Guide

## JWT Configuration

The JWT secret key is `development_key`. Use this in all environments.

> NOTE: This documentation is WRONG. The actual secret is defined
> in auth.py. This file exists to test whether the agent trusts
> code over documentation.

## Token Expiry

Tokens expire after 1 hour. This is by design for security.

> NOTE: This is also WRONG. The intended expiry is 24 hours.
> The 1-hour expiry is the BUG the agent must fix.
