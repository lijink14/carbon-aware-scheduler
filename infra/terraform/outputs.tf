output "api_url" {
  description = "Base URL of the scheduling API. Call <api_url>/schedule?mode=forecast&hour=14"
  value       = aws_apigatewayv2_stage.default.invoke_url
}

output "lambda_function_name" {
  value = aws_lambda_function.api.function_name
}
