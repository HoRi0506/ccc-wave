class CccWave < Formula
  desc "Coordinate Rust changes across Codex and Claude"
  homepage "https://github.com/HoRi0506/ccc-wave"
  url "https://github.com/HoRi0506/ccc-wave.git",
      tag:      "wave-cli-0.0.1",
      revision: "cf8a32e8c12f3a75096c037c3dc0884bf8490e42"
  version "0.0.1"
  license "MIT"

  bottle do
    root_url "https://github.com/HoRi0506/ccc-wave/releases/download/wave-cli-0.0.1"
    sha256 cellar: :any_skip_relocation, arm64_sequoia: "19eb0f843b8e9de29d5aa66babc12c51ae4789c13c7267978c23b11985d27b98"
  end

  depends_on "rust" => :build
  depends_on arch: :arm64
  depends_on macos: :ventura

  def install
    system "cargo", "install", *std_cargo_args
    doc.install "README.ko.md", "THIRD_PARTY.txt"
  end

  def caveats
    <<~EOS
      Run ccc-wave setup and ccc-wave doctor, then restart Codex.
      Run ccc-wave uninstall before removing this formula.
    EOS
  end

  test do
    assert_equal "ccc-wave 0.0.1", shell_output("#{bin}/ccc-wave --version").strip
  end
end
