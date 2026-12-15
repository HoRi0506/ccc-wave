class CccWave < Formula
  desc "Coordinate Rust changes across Codex and Claude"
  homepage "https://github.com/HoRi0506/ccc-wave"
  url "https://github.com/HoRi0506/ccc-wave.git",
      tag:      "wave-cli-0.0.2",
      revision: "bf84ef938f8f3d47e95a5bbd32e374cdae33c64f"
  version "0.0.2"
  license "MIT"

  bottle do
    root_url "https://github.com/HoRi0506/ccc-wave/releases/download/wave-cli-0.0.2"
    sha256 cellar: :any_skip_relocation, arm64_sequoia: "8a9a78f79548689b57d19cb4af293ec2c0a0b4e3bf8e9851874422403353bee6"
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
    assert_equal "ccc-wave 0.0.2", shell_output("#{bin}/ccc-wave --version").strip
  end
end
