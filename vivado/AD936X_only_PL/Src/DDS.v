`timescale 1ns / 1ps
//////////////////////////////////////////////////////////////////////////////////
// Company: 
// Engineer: 
// 
// Create Date: 2023/09/08 13:17:48
// Design Name: 
// Module Name: DDS
// Project Name: 
// Target Devices: 
// Tool Versions: 
// Description: 
// 
// Dependencies: 
// 
// Revision:
// Revision 0.01 - File Created
// Additional Comments:
// 
//////////////////////////////////////////////////////////////////////////////////

module DDS
#(  parameter [31:0] CLK_Freq = 125_000_000,
    parameter [63:0] Out_Freq_mHz = 1000_000_000,
    parameter [31:0] Pword = 0
    )
    (
    input   wire        		clk,                            //Clock
	input   wire        		reset_n,                        //Reset
	output  wire        [11:0]  sine_out                 		//Output data
);


//Initial parameters
parameter [95:0] Fword = {Out_Freq_mHz[63:0],32'b0}/CLK_Freq/1000;               //Phase increment
//parameter [95:0] Fword = 171_798_692;               //Phase increment



//Phase accumulator
reg [31:0] Fcnt;                        //Phase accumulator
always @(posedge clk or negedge reset_n)
   begin
	if(!reset_n)
		Fcnt <= 32'd0;                  //Fcnt: 32-bit phase accumulator
	else
		Fcnt <= Fcnt + Fword;           //Fcnt advances by Fword on every clock
   end


//ROM read
wire [11:0]rom_addr;                     //ROM address  
assign rom_addr = Fcnt[31:20] + Pword;   //ROM read address
//Read the waveform from ROM at this address
wire [11:0] wave_data;                  //Waveform data from ROM
wire [11:0] signed_wave_data;
assign signed_wave_data = wave_data[11] ? (wave_data - 2048) : {2048 - wave_data};
blk_mem_gen_0 rom(
	.addra(rom_addr),
	.clka(clk),
	.douta(wave_data)
	);
//Waveform output register 
reg signed[11:0] wave_data_r;

always @(posedge clk)
begin
	wave_data_r <= wave_data[11] ? signed_wave_data : {1'b1,signed_wave_data[10:0]};
end

assign sine_out = wave_data_r[11] ? {1'b1,~wave_data_r[10:0]+1} : wave_data_r;




endmodule
