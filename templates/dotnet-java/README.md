# dotnet-java template
.NET 8 SDK, OpenJDK 21, Maven and Gradle with VS Code in the browser (`images/dotnet-java`, on the Ubuntu Server image).
`main.tf` is **generated** from `ubuntu-server` by `scripts/gen-templates.py` (same isolation, limits, secrets, profiles).
Verified: `dotnet new console && dotnet run`, `java -version`, `mvn -v` inside a workspace.
