// Third-order CIC (sinc^3) decimator, ratio 128, for a 1-bit delta-sigma stream.
//
// Local design; see rtl/README.md for provenance and the output timing.
//
// din = 1 means +1, din = 0 means -1. Only cycles with din_valid = 1 count.
// Every 128th accepted bit produces one signed 16-bit word,
// round(value * 32768) saturated to [-32768, 32767], with dout_valid high for
// the one clock that follows that bit.
//
// Reset is synchronous and active high. All registers clear, which is the same
// as a history of din = 0 (-1.0).
`timescale 1ns/1ps
module sinc3_decimator (
    input  wire               clk,
    input  wire               rst,
    input  wire               din,
    input  wire               din_valid,
    output reg  signed [15:0] dout,
    output reg                dout_valid
);
    localparam LOG2R = 7;              // R = 128
    localparam W     = 3 * LOG2R + 1;  // 22 bits hold 0 .. R^3 = 2^21
    localparam SHIFT = 3 * LOG2R - 16; // 2^20 (full scale) -> 2^15

    // Integrators wrap modulo 2^W; the combs cancel the wrap.
    reg [W-1:0] i1, i2, i3;
    reg [W-1:0] z1, z2, z3;
    reg [LOG2R-1:0] count;

    wire [W-1:0] i3_next = i3 + i2;
    wire [W-1:0] c1 = i3_next - z1;
    wire [W-1:0] c2 = c1 - z2;
    wire [W-1:0] c3 = c2 - z3;         // unipolar CIC output, 0 .. 2^21

    // Remove the mid-scale offset, round half up, saturate.
    wire signed [W:0] bipolar = $signed({1'b0, c3}) - $signed(23'sd1048576);
    wire signed [W:0] rounded = (bipolar + $signed(23'sd16)) >>> SHIFT;
    wire signed [15:0] saturated =
        (rounded > 23'sd32767)  ? 16'sh7fff :
        (rounded < -23'sd32768) ? 16'sh8000 : rounded[15:0];

    always @(posedge clk) begin
        if (rst) begin
            i1 <= 0; i2 <= 0; i3 <= 0;
            z1 <= 0; z2 <= 0; z3 <= 0;
            count <= 0;
            dout <= 0;
            dout_valid <= 1'b0;
        end else begin
            dout_valid <= 1'b0;
            if (din_valid) begin
                i1 <= i1 + {{(W-1){1'b0}}, din};
                i2 <= i2 + i1;
                i3 <= i3_next;
                count <= count + 1'b1;
                if (&count) begin
                    z1 <= i3_next;
                    z2 <= c1;
                    z3 <= c2;
                    dout <= saturated;
                    dout_valid <= 1'b1;
                end
            end
        end
    end
endmodule
